"""Single-host ledger. A reservation survives a lost response or a process crash."""

import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from recovery.advisory import CRITICAL, baseline

from .evidence import DAY, Fenced

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(site TEXT, name TEXT, data TEXT, PRIMARY KEY(site,name));
CREATE TABLE IF NOT EXISTS jobs(
    site TEXT, ident INTEGER, version TEXT, opened INTEGER, lease INTEGER, owner TEXT,
    snapshot TEXT, evidence TEXT DEFAULT '[]', closed INTEGER, report TEXT,
    spent INTEGER DEFAULT 0, reads INTEGER DEFAULT 0,
    PRIMARY KEY(site,ident,version));
CREATE TABLE IF NOT EXISTS retired(
    site TEXT, incident INTEGER, critical INTEGER, PRIMARY KEY(site,incident));
CREATE TABLE IF NOT EXISTS members(
    site TEXT, incident INTEGER, ident INTEGER, version TEXT,
    PRIMARY KEY(site,incident,version));
CREATE TABLE IF NOT EXISTS attempts(
    site TEXT, ident INTEGER, version TEXT, at INTEGER, model TEXT, tokens INTEGER, nano_usd INTEGER, synthetic INTEGER);
CREATE INDEX IF NOT EXISTS daily ON attempts(site,at);
CREATE TABLE IF NOT EXISTS polls(site TEXT, at INTEGER, reviews TEXT, PRIMARY KEY(site,at));
CREATE INDEX IF NOT EXISTS completed ON jobs(site,closed);
"""


class Limit(Exception):
    pass


class Ledger:
    def __init__(self, path, site, clock=time.time, per_case=6, daily=30):
        self.site, self.clock = site, clock
        self.per_case, self.daily = per_case, daily
        self.db = sqlite3.connect(path, timeout=2, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA max_page_count=32768")  # 128 MiB at the default 4 KiB
        self.db.executescript(SCHEMA)
        self.owner = secrets.token_hex(16)

    @contextmanager
    def atomic(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def now(self):
        return int(self.clock())

    def sql(self, query, *args):
        return self.db.execute(query, (self.site, *args))

    def get(self, name, default=None):
        row = self.sql("SELECT data FROM settings WHERE site=? AND name=?", name).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, name, value):
        self.sql("INSERT OR REPLACE INTO settings VALUES(?,?,?)", name, json.dumps(value))

    def jobs(self, ident):
        return self.sql(
            """SELECT j.* FROM members m JOIN jobs j USING(site,ident,version)
            WHERE site=? AND m.incident=? ORDER BY j.opened,j.rowid""",
            ident,
        ).fetchall()

    def claim(self, case):
        now = self.now()
        with self.atomic():
            if self.sql(
                "SELECT 1 FROM jobs WHERE site=? AND lease>? AND closed IS NULL", now
            ).fetchone():
                return None
            critical = baseline(case["state"], case["reason"]) == CRITICAL
            for member in case["members"]:
                jobs = self.jobs(member)
                retired = self.sql(
                    "SELECT critical FROM retired WHERE site=? AND incident=?", member
                ).fetchone()
                if retired and (not critical or retired["critical"]):
                    return None
                for job in jobs:
                    if job["version"] == case["version"]:
                        if job["closed"] is not None:
                            return None
                        self.sql(
                            "UPDATE jobs SET owner=?2,lease=?3 WHERE site=?1 AND ident=?4 AND version=?5",
                            self.owner,
                            now + 70,
                            job["ident"],
                            job["version"],
                        )
                        # Resume against the original, fixed observation window.
                        case.update(json.loads(job["snapshot"]))
                        return json.loads(job["evidence"])
                # Never let the planner's lifetime limit hide an independently
                # established integrity risk. No planner is allowed on this path.
                if any(j["report"] and json.loads(j["report"])["cause"] == CRITICAL for j in jobs):
                    return None
                if len(jobs) >= 2 and not critical:
                    return None
            self.sql(
                """INSERT INTO jobs(site,ident,version,opened,lease,owner,snapshot)
                VALUES(?,?,?,?,?,?,?)""",
                case["id"],
                case["version"],
                now,
                now + 70,
                self.owner,
                json.dumps(case),
            )
            for member in case["members"]:
                self.sql("INSERT INTO members VALUES(?,?,?,?)", member, case["id"], case["version"])
            return []

    def check(self, case):
        if not self.sql(
            """SELECT 1 FROM jobs WHERE site=? AND ident=? AND version=? AND owner=?
            AND closed IS NULL AND lease>?""",
            case["id"],
            case["version"],
            self.owner,
            self.now(),
        ).fetchone():
            raise Fenced

    def checkpoint(self, case, spent, reading=False):
        # Bound a crash between durable checkpoints. Unfinished operations consume
        # their full time slice and tool reads are reserved before any source I/O.
        with self.atomic():
            self.check(case)
            if reading and not self.budget(case)["reads"]:
                raise Limit
            self.sql(
                """UPDATE jobs SET spent=?2,reads=reads+?3
                WHERE site=?1 AND ident=?4 AND version=?5""",
                spent,
                int(reading),
                case["id"],
                case["version"],
            )

    def save(self, case, observations):
        with self.atomic():
            self.check(case)
            self.sql(
                "UPDATE jobs SET evidence=?2 WHERE site=?1 AND ident=?3 AND version=?4",
                json.dumps(observations),
                case["id"],
                case["version"],
            )

    def finish(self, case, report):
        with self.atomic():
            self.check(case)
            self.sql(
                "UPDATE jobs SET report=?2,closed=?3 WHERE site=?1 AND ident=?4 AND version=?5",
                json.dumps(report),
                self.now(),
                case["id"],
                case["version"],
            )
            if report["synthetic"]:
                return
            self.set("last_case", case["id"])
            self.set("decision", report["status"])
            self.set("last_result", report["status"])

    def today(self):
        start = self.now() // DAY * DAY
        return self.sql(
            "SELECT count(*) FROM attempts WHERE site=? AND at>=? AND at<?", start, start + DAY
        ).fetchone()[0]

    def budget(self, case):
        reads = elapsed = attempts = 0
        for member in case["members"]:
            if self.sql("SELECT 1 FROM retired WHERE site=? AND incident=?", member).fetchone():
                return dict(requests=0, daily=max(0, self.daily - self.today()), reads=0, ms=0)
            jobs = self.jobs(member)
            reads = max(reads, sum(j["reads"] for j in jobs))
            elapsed = max(
                elapsed,
                sum(json.loads(j["report"])["elapsed_ms"] if j["report"] else j["spent"] for j in jobs),
            )
            attempts = max(
                attempts,
                self.sql(
                    """SELECT count(*) FROM attempts JOIN members
                USING(site,ident,version) WHERE site=? AND incident=?""",
                    member,
                ).fetchone()[0],
            )
        return dict(
            requests=max(0, self.per_case - attempts),
            daily=max(0, self.daily - self.today()),
            reads=max(0, 5 - reads),
            ms=max(0, 60000 - elapsed),
        )

    def reserve(self, case, model, synthetic=False):
        with self.atomic():
            self.check(case)
            budget = self.budget(case)
            if not budget["requests"] or not budget["daily"] or self.get("suspended"):
                raise Limit
            return self.sql(
                """INSERT INTO attempts(site,ident,version,at,model,synthetic)
                VALUES(?,?,?,?,?,?)""",
                case["id"],
                case["version"],
                self.now(),
                model,
                int(synthetic),
            ).lastrowid

    def usage(self, attempt, tokens, estimate=None):
        if type(tokens) is int and 0 <= tokens <= 1_000_000:
            self.sql(
                "UPDATE attempts SET tokens=?2,nano_usd=?3 WHERE site=?1 AND rowid=?4",
                tokens,
                estimate,
                attempt,
            )

    def counts(self, case):
        return dict(
            self.sql(
                """SELECT count(*) AS requests,sum(tokens) AS tokens,count(tokens) AS known,
            CASE WHEN count(*)=count(nano_usd) THEN sum(nano_usd) END AS estimated_nano_usd
            FROM attempts WHERE site=? AND ident=? AND version=?""",
                case["id"],
                case["version"],
            ).fetchone()
        )

    def pulse(self, reviews, interval):
        now = self.now()
        with self.atomic():
            previous = self.get("last_poll")
            if previous is None or not 0 <= now - previous <= interval * 2 + 60 or len(reviews) > 256:
                self.set("coverage_since", now)
            if self.get("reviews") != reviews or not previous or now // DAY != previous // DAY:
                self.sql("INSERT OR REPLACE INTO polls VALUES(?,?,?)", now, json.dumps(reviews[:256]))
                self.set("reviews", reviews)
            self.set("last_poll", now)
            if not previous or now // DAY != previous // DAY:
                self.sql("DELETE FROM polls WHERE site=? AND at<?", now - 21 * DAY)
                self.sql("DELETE FROM attempts WHERE site=? AND at<?", now - 30 * DAY)
                cutoff = now - 30 * DAY
                # Retain only a compact admission tombstone. A long-lived incident
                # must not regain provider budget when its detailed report expires.
                self.sql(
                    """INSERT INTO retired(site,incident,critical)
                    SELECT site,incident,max(coalesce(json_extract(report,'$.cause')='committed_mismatch',0))
                    FROM jobs JOIN members USING(site,ident,version)
                    WHERE site=? AND opened<? AND incident>0 GROUP BY site,incident
                    ON CONFLICT(site,incident) DO UPDATE SET critical=max(retired.critical,excluded.critical)""",
                    cutoff,
                )
                self.sql(
                    """DELETE FROM members WHERE site=? AND (ident,version) IN
                    (SELECT ident,version FROM jobs WHERE site=? AND opened<?)""",
                    self.site,
                    cutoff,
                )
                self.sql("DELETE FROM jobs WHERE site=? AND opened<?", cutoff)

    def status(self):
        result = {
            k: self.get(k)
            for k in (
                "last_poll",
                "last_case",
                "decision",
                "last_handoff",
                "suspended",
                "mode",
                "error",
            )
        }
        result.update(
            self.sql(
                """SELECT count(*) FILTER(WHERE closed IS NULL AND lease>?2) AS queue,
            count(*) FILTER(WHERE json_extract(report,'$.status') IN ('failed','limited','denied','configuration_error','suspended')) AS failures
            FROM jobs WHERE site=?1 AND ident>0""",
                self.now(),
            ).fetchone()
        )
        result.update(
            attempts_today=self.today(),
            remaining_today=max(0, self.daily - self.today()),
            last_result=self.get("last_result"),
        )
        return result


def inspect(path, ident=None, site=None):
    # status and report cannot create a database, take work or initialize clients.
    db = sqlite3.connect(Path(path).absolute().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        if site is None:
            selected = db.execute(
                "SELECT data FROM settings WHERE site='' AND name='current'"
            ).fetchone()
            if selected:
                site = json.loads(selected[0])
            else:
                sites = db.execute("SELECT DISTINCT site FROM settings LIMIT 2").fetchall()
                if len(sites) != 1:
                    return
                site = sites[0][0]
        for row in db.execute("SELECT DISTINCT site FROM settings WHERE site=?", (site,)):
            view = Ledger.__new__(Ledger)
            view.db, view.clock, view.site = db, time.time, row["site"]
            view.daily = view.get("daily", 30)
            if not ident:
                yield view.status()
            else:
                for job in view.jobs(ident):
                    if job["report"]:
                        yield json.loads(job["report"])
    finally:
        db.close()
