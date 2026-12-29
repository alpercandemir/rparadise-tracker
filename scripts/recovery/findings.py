"""Read a typed local projection. The recovery dispatcher alone decides what to send."""

import json
import os
import re
import stat
import threading
from datetime import UTC, datetime

from .advisory import (
    BLOCKED,
    CAUSES,
    CHECKS,
    CRITICAL,
    HISTORY,
    LOCAL,
    POOL,
    REASONS,
    STATES,
    UNKNOWN,
    baseline,
    contradicted,
    digest,
    eligible,
    number,
    signature,
    supported,
    valid_counts,
)
from .db import one

HEADER = "AI Investigation • Weekly Summary"
PREFIX = "investigation-"
LIMIT = 512 * 1024
PRIORITY = (CRITICAL, LOCAL, POOL, HISTORY)
FAILURES = ("failed", "limited", "configuration_error", "denied", "suspended")
MIXES = {"0": "Main", "1": "Mellow", "2": "RockIt!"}


def enabled():
    return os.getenv("INVESTIGATION_ENABLED", "false").lower() == "true"


def timestamp(n):
    return number(n, 4102444800, 1)


def ids(values, limit):
    return (
        type(values) is list
        and len(values) <= limit
        and all(number(i, 2**63 - 1, 1) for i in values)
        and len(values) == len(set(values))
    )


def valid(row, now):
    if set(row) != set(
        "id members channels version revision state reason start end at cause status ai calls ms facts".split()
    ):
        return False
    members, channels = row["members"], row["channels"]
    state, reason, cause = row["state"], row["reason"], row["cause"]
    facts, status = row["facts"], row["status"]
    return (
        ids(members, 3)
        and members
        and number(row["id"], 2**63 - 1, 1)
        and row["id"] == min(members)
        and type(channels) is list
        and len(channels) == len(set(channels)) == len(members)
        and all(c in MIXES for c in channels)
        and re.fullmatch("[a-f0-9]{64}", row["version"])
        and number(row["revision"], 2**63 - 1, 1)
        and state in STATES
        and eligible(state, reason, True)
        and reason in REASONS
        and cause in CAUSES
        and all(timestamp(row[k]) for k in ("start", "end", "at"))
        and row["end"] - row["start"] == 300
        and row["end"] <= row["at"] <= now
        and number(row["ms"], 60000)
        and number(row["calls"], 6)
        and type(row["ai"]) is bool
        and status
        in (*FAILURES, "baseline", "baseline_only", "completed", "no_evidence", "unsupported")
        and row["ai"] == (status == "completed")
        and (status != "completed" or row["calls"] > 0)
        and (status == "baseline") == (cause in (CRITICAL, BLOCKED))
        and (baseline(state, reason) == UNKNOWN or status == "baseline")
        and (status not in ("baseline", "baseline_only", "no_evidence") or row["calls"] == 0)
        and (cause != LOCAL or len(channels) == 1)
        and (cause not in (POOL, LOCAL, HISTORY) or status == "completed" and row["ai"])
        and type(facts) is dict
        and len(facts) <= 5
        and all(valid_counts(k, v) for k, v in facts.items())
        and supported(cause, state, reason, facts)
        and not contradicted(cause, facts)
    )


def load(site, revision, now, path="/handoff/feed.json"):
    try:
        try:
            os.lstat(os.path.join(os.path.dirname(path), "paused"))
            return
        except FileNotFoundError:
            pass
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
                return
            feed = json.loads(file.read(LIMIT + 1))
        if (
            set(feed) == set("schema site revision at interval since cases usage reviews".split())
            and number(feed["schema"], 1, 1)
            and feed["site"] == site
            and number(feed["revision"], 2**63 - 1, 1)
            and revision == feed["revision"]
            and number(feed["interval"], 900, 10)
            and timestamp(feed["at"])
            and 0 <= now - feed["at"] <= feed["interval"] * 2 + 60
            and timestamp(feed["since"])
            and feed["since"] <= feed["at"]
            and type(feed["cases"]) is list
            and len(feed["cases"]) <= 256
            and all(valid(r, feed["at"]) and r["revision"] <= revision for r in feed["cases"])
            and type(feed["usage"]) is list
            and len(feed["usage"]) <= 512
            and all(
                timestamp(t)
                and t <= feed["at"]
                and (n is None or number(n))
                and (price is None or n is not None and number(price, 10**13))
                for t, n, price in feed["usage"]
            )
            and type(feed["reviews"]) is list
            and len(feed["reviews"]) <= 128
            and all(timestamp(t) and t <= feed["at"] and ids(v, 256) for t, v in feed["reviews"])
        ):
            return feed
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError):
        return None


_reader = threading.BoundedSemaphore(1)


def bounded_load(site, revision, now):
    # A blocked mount must not hold up Phase 1. At most one stalled daemon
    # reader can exist, and a late result is discarded, never cached.
    if not _reader.acquire(blocking=False):
        return
    result = []

    def read():
        try:
            result.append(load(site, revision, now))
        finally:
            _reader.release()

    thread = threading.Thread(target=read, daemon=True)
    try:
        thread.start()
    except RuntimeError:
        _reader.release()
        return
    thread.join(0.1)
    if result:
        return result[0]


def current_feed(db, now):
    if enabled():
        row = one(
            db,
            """SELECT installation_id::text AS site,revision FROM recovery.installation
                    CROSS JOIN recovery.control WHERE mode IN ('auto','observe')""",
        )
        if row:
            return bounded_load(row["site"], row["revision"], int(now.timestamp()))


def latest(feed):
    selected = {}
    for row in sorted(feed["cases"], key=lambda r: r["at"], reverse=True):
        selected.setdefault(row["id"], row)
    return selected


def historical_feed(db, feed, end):
    # Mutable states can change after a report. Only the incident identity and
    # channel are immutable. Check them in bulk, including the review snapshot.
    if not feed:
        return
    identities = {i for row in feed["cases"] for i in row["members"]}
    reviews = [pair for pair in feed["reviews"] if pair[0] < end.timestamp()]
    if reviews:
        identities.update(max(reviews, key=lambda pair: pair[0])[1])
    if not identities:
        return feed
    rows = db.execute(
        "SELECT id,channel FROM recovery.incident WHERE id=ANY(%s)", (sorted(identities),)
    ).fetchall()
    channels = {r["id"]: r["channel"] for r in rows}
    if channels.keys() == identities and all(
        [channels[i] for i in row["members"]] == row["channels"] for row in feed["cases"]
    ):
        return feed


def weekly(feed, start, end):
    if not feed:
        return HEADER + "\nUnavailable. Check investigation status and feed freshness."
    start, end = int(start.timestamp()), int(end.timestamp())
    cases = list(latest(dict(cases=[r for r in feed["cases"] if start <= r["at"] < end])).values())
    reviews = [pair for pair in feed["reviews"] if pair[0] < end]
    covered_end = feed["since"] < end <= feed["at"] and bool(reviews)
    outstanding = len(max(reviews, key=lambda pair: pair[0])[1]) if covered_end else "unavailable"
    complete = feed["since"] <= start and covered_end
    usage = [n for at, n, _ in feed["usage"] if start <= at < end]
    prices = [p for at, _, p in feed["usage"] if start <= at < end]
    cost = "Cost unavailable"
    if prices and None not in prices and complete:
        cost = f"Estimated cost USD {sum(prices) / 1_000_000_000:.6f}"
    total = sum(n for n in usage if n is not None)
    tokens = str(total) if None not in usage else f"{total} known (partial)"
    if usage and all(n is None for n in usage) or not usage and not complete:
        tokens = "unavailable"
    if not cases and not usage and not complete:
        return f"{HEADER}\nPartial coverage. Activity unavailable. Reviews at end {outstanding}."
    failed = sum(r["status"] in FAILURES for r in cases)
    probable = [r for r in cases if r["cause"] in (POOL, HISTORY, LOCAL)]
    uncertain = sum(r["cause"] == UNKNOWN and r["status"] not in FAILURES for r in cases)
    priority = sorted(
        (r for r in cases if r["cause"] in PRIORITY), key=lambda r: PRIORITY.index(r["cause"])
    )
    coverage = "Complete" if complete else "Partial, observed counts only"
    lines = [
        HEADER,
        coverage + (" • Zero activity" if not cases and not usage else ""),
        f"Distinct cases {len(cases)}. Completed {len(cases) - failed}. Probable {len(probable)}.",
        f"Insufficient evidence {uncertain}. Failed or limited {failed}. Reviews at end {outstanding}.",
        f"Gemini attempts {len(usage)}. Tokens {tokens}. {cost}.",
    ]
    lines.extend(f"RP-{r['id']:04} • {CAUSES[r['cause']]}" for r in priority[:3])
    return "\n".join(lines)


def current_incidents(db, records):
    members = sorted({i for record in records for i in record["members"]})
    rows = db.execute(
        """SELECT i.id,i.channel,i.state,i.reason,i.confirmed,i.restored,i.detected,i.end_at,
                  o.created AS alerted
        FROM recovery.incident i LEFT JOIN recovery.outbox o ON o.token='RP-'||i.id||'-'||i.state
        WHERE i.id=ANY(%s) AND i.resolved IS NULL""",
        (members,),
    ).fetchall()
    return {r["id"]: r for r in rows}


def matches(current, record):
    rows = [current[i] for i in record["members"] if i in current]
    if len(rows) != len(record["members"]) or signature(rows) != record["version"]:
        return False
    head = rows[0]
    stamp = head["detected"]
    if record["state"] in ("review", "failed"):
        stamp = head.get("alerted") or stamp
    if record["state"] == "degraded":
        if not eligible("degraded", record["reason"], all(r.get("alerted") for r in rows)):
            return False
        if not int(stamp.timestamp()) <= record["end"] <= int((head["end_at"] or stamp).timestamp()):
            return False
    elif record["end"] != int(stamp.timestamp()):
        return False
    return (
        all(
            r["detected"] == head["detected"]
            and r["state"] == record["state"]
            and r["reason"] == record["reason"]
            for r in rows
        )
        and [r["channel"] for r in rows] == record["channels"]
    )


def receipt(record):
    # Bind a pending payload to its exact facts separately from the stable
    # delivery identity. Retain scope and interval for later corrections.
    return dict(
        binding=digest(record),
        cause=record["cause"],
        channels=record["channels"],
        start=record["start"],
        end=record["end"],
    )


def semantic(row):
    cause = row["cause"]
    severity = "critical" if cause == CRITICAL else "action" if cause == LOCAL else "probable"
    return [cause, severity, cause + "_check"]


def token(site, row, kind):
    return PREFIX + digest([site, row["id"], kind, semantic(row)])


def refutes(cause, facts):
    # A competing explanation can make a new claim too weak to send without
    # disproving an old one. Withdraw only on a directly inconsistent observation.
    collector = facts.get("inspect_collector", {})
    if cause in (POOL, HISTORY):
        if collector.get("scrape") == 0:
            return True
        opposite = "fresh" if cause == POOL else "stale"
        return collector.get("scrape") == 1 and collector.get(opposite) == 3
    if cause == LOCAL:
        return facts.get("compare_channels", {}).get("healthy_peers", 2) < 2
    return False


def change(previous, row):
    cause = row["cause"]
    if previous:
        if previous["cause"] == cause:
            return
        same_window = all(previous[k] == row[k] for k in ("start", "end", "channels"))
        if same_window and cause != CRITICAL and refutes(previous["cause"], row["facts"]):
            return "correction"
        if cause in PRIORITY:
            return "update"
    elif cause in PRIORITY:
        return {CRITICAL: "critical", LOCAL: "action"}.get(cause, "finding")


def message(row, kind, previous, zone):
    def local(key):
        return datetime.fromtimestamp(row[key], UTC).astimezone(zone).isoformat(timespec="seconds")

    ref = f"RP-{row['id']:04}"
    cause, facts = row["cause"], row["facts"]
    title = "AI Investigation" if row["ai"] else "Investigation"
    label = {
        "action": "Action required",
        "correction": "Correction",
        "update": "Update",
        "critical": "Critical",
    }.get(kind)
    if label:
        title += " • " + label
    title += f" • {ref} • {CAUSES[cause]}"
    channels = ", ".join(MIXES[c] for c in row["channels"])
    lines = [
        f"{ref} • {channels} • {row['state']} as of {local('at')}",
        f"Evidence window {local('start')} to {local('end')}.",
        f"Recovery finding {row['reason']}. {CAUSES[cause]}.",
    ]
    if previous:
        label = "Previous conclusion withdrawn. " if kind == "correction" else "Previous finding. "
        lines.append(label + CAUSES[previous["cause"]] + ".")
    if cause == POOL:
        lines.append(
            f"Scrape healthy. Three stale mixes. {facts['inspect_logs']['overlap']} minute(s) "
            "with persistence errors and connection timeouts. Exact cause uncertain."
        )
    elif cause == HISTORY:
        lines.append("All three mixes fresh. Throttled history and incomplete coverage.")
    elif cause == LOCAL:
        lines.append("Identity conflict. Two peers verified. Exact match uncertain.")
    elif cause == CRITICAL:
        v = facts.get("inspect_verification", {})
        lines.append(
            f"Applied {v.get('applied', 'unknown')}. Committed readback mismatch. Integrity at risk."
        )
    else:
        lines.append("New evidence contradicts the earlier claim. Cause uncertain.")
    lines.extend(
        [
            CHECKS[cause],
            f"Elapsed {row['ms']} ms. Gemini requests {row['calls']}.",
            "Advisory only. No repair authorized.",
            f"task investigation:report INCIDENT={row['id']}",
        ]
    )
    return title, "\n".join(lines)


def enqueue_next(db, cfg, feed, now, enqueue):
    if not feed:
        return
    rows = [r for r in latest(feed).values() if now.timestamp() - r["at"] <= 86400]
    if not rows:
        return
    # One bounded lookup per pass, even when the window contains many cases.
    history = db.execute(
        """SELECT incident,kind,token,sent,investigation,exhausted FROM recovery.outbox
        WHERE incident=ANY(%s) AND kind LIKE 'investigation-%%'
        ORDER BY sent DESC NULLS LAST,created DESC LIMIT 1024""",
        ([r["id"] for r in rows],),
    ).fetchall()
    existing = {r["token"]: r for r in history}
    sent = {}
    for item in history:
        if item["sent"]:
            sent.setdefault(item["incident"], item["investigation"])
    candidates = []
    for row in rows:
        previous = sent.get(row["id"])
        kind = change(previous, row)
        if kind:
            key = token(feed["site"], row, kind)
            old = existing.get(key)
            if not old or (
                not old["sent"] and not old["exhausted"] and old["investigation"] != receipt(row)
            ):
                candidates.append((row, kind, previous, key))
    candidates.sort(key=lambda x: x[1] != "correction" and x[0]["cause"] != CRITICAL)
    if not candidates:
        return
    current = current_incidents(db, (c[0] for c in candidates))
    for row, kind, previous, key in candidates:
        if matches(current, row):
            subject, body = message(row, kind, previous, cfg.zone)
            enqueue(
                db,
                key,
                PREFIX + kind + "-" + row["cause"],
                subject,
                body,
                now,
                row["id"],
                investigation=receipt(row),
            )
            return


def deliverable(db, row, feed, now):
    if not feed:
        return False
    record = latest(feed).get(row["incident"])
    kind = row["kind"].split("-")[1]
    return (
        record
        and now.timestamp() - record["at"] <= 86400
        and row["token"] == token(feed["site"], record, kind)
        and row["investigation"] == receipt(record)
        and matches(current_incidents(db, [record]), record)
    )
