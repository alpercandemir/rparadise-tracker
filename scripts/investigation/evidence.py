"""Fixed read-only sources. No query strings, times or targets come from the planner."""

import json
import math
from collections import Counter
from datetime import UTC, datetime
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlencode

from recovery.advisory import (
    CONFLICTS,
    REASONS,
    STATES,
    eligible,
    signature,
    valid_counts,
)

DAY = 86400
MIXES = ("main", "mellow", "rock")


def instant(seconds):
    return datetime.fromtimestamp(seconds, UTC)


def connect():
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(
        host="postgres",
        dbname="radioparadise",
        user="investigation_reader",
        password=Path("/run/secrets/investigation_password").read_text().strip(),
        autocommit=True,
        connect_timeout=3,
        row_factory=dict_row,
        options="-c timezone=UTC -c statement_timeout=1800 -c lock_timeout=300 -c default_transaction_read_only=on",
    )


def cases(rows, now, since=None):
    if since is None:
        since = now - DAY
    groups = {}
    for row in rows:
        state, reason = row["state"], row["reason"]
        alerted = int((row.get("alerted") or row["detected"]).timestamp())
        if (
            row["resolved"]
            or row["channel"] not in ("0", "1", "2")
            or not since <= alerted <= now
            or not eligible(state, reason, row["escalated"])
        ):
            continue
        # Only coalesce identical cross-mix events from the very same scan.
        key = (row["detected"], state, reason) if state in ("degraded", "outage") else row["id"]
        group = groups.setdefault(key, [])
        if any(r["channel"] == row["channel"] for r in group):
            groups[row["id"]] = [row]
        else:
            group.append(row)
    for group in groups.values():
        group.sort(key=lambda x: x["id"])
        head = group[0]
        # Anchor the data to the incident, never to a later polling heartbeat.
        # For a review the issue is the conflict observed by the scan, which can
        # be much later than the broadcast. Keep the symptom interval separate.
        stamp = head["detected"]
        if head["state"] == "degraded":
            stamp = head["end_at"] or stamp
        elif head["state"] in ("failed", "review"):
            stamp = head.get("alerted") or stamp
        end = int((stamp or head["detected"]).timestamp())
        if end > now:
            continue
        yield dict(
            id=head["id"],
            members=[r["id"] for r in group],
            channels=[r["channel"] for r in group],
            state=head["state"],
            reason=head["reason"] if head["reason"] in REASONS else "unknown",
            version=signature(group),
            begin=int(head["begin_at"].timestamp()),
            end=end,
            scan_bound=(stamp or head["detected"]).isoformat(),
            symptom_end=int(head["end_at"].timestamp()) if head["end_at"] else None,
            start=end - 300,
            baseline_start=end - 600,
            detected=int(head["detected"].timestamp()),
            confirmed=sum(r["confirmed"] for r in group),
            restored=sum(r["restored"] for r in group),
        )


class Database:
    def __init__(self, db):
        self.db = db

    def rows(self, sql, *params):
        return self.db.execute(sql, params).fetchall()

    def control(self):
        (row,) = self.rows("SELECT * FROM investigation.control")
        if row["mode"] not in ("auto", "observe", "paused"):
            raise ValueError("control unavailable")
        return row

    def recent(self, now, since=None, cursor=None):
        # The Phase 1 token dates escalation even when detection is much older.
        # Page through eligible rows so completed claims cannot hide the tail.
        since = now - DAY if since is None else since
        stamp, ident = cursor or ("1970-01-01T00:00:00+00:00", 0)
        rows = self.rows(
            """SELECT * FROM investigation.incidents
            WHERE resolved IS NULL AND coalesce(alerted,detected) BETWEEN %s AND %s
            AND state=ANY(%s)
            AND (state <> 'degraded' OR escalated OR reason IN ('changed_source','archive_disagrees'))
            AND (state <> 'failed' OR reason='committed_readback_mismatch')
            AND (detected,id)>(%s,%s) ORDER BY detected,id LIMIT 49""",
            instant(since),
            instant(now),
            list(STATES),
            datetime.fromisoformat(stamp),
            ident,
        )
        self.next_page = None
        if len(rows) > 48:
            page = [r for r in rows if r["detected"] != rows[-1]["detected"]] or rows[:48]
            self.next_page = [page[-1]["detected"].isoformat(), page[-1]["id"]]
            rows = page
        return sorted(cases(rows, now, since), key=lambda c: c["state"] != "failed")

    def current(self, case):
        rows = self.rows(
            """SELECT * FROM investigation.incidents
            WHERE id=ANY(%s) AND resolved IS NULL""",
            case["members"],
        )
        return signature(rows) == case.get("incident_version", case["version"])

    def reviews(self):
        return [
            r["id"]
            for r in self.rows("""SELECT id FROM investigation.incidents
            WHERE resolved IS NULL AND state IN ('review','failed') ORDER BY id LIMIT 257""")
        ]

    def scans(self, case):
        return self.rows(
            """SELECT * FROM investigation.scans WHERE started BETWEEN %s AND %s
            ORDER BY started DESC LIMIT 64""",
            instant(case["baseline_start"]),
            datetime.fromisoformat(case["scan_bound"]),
        )

    def useful(self, case):
        # Phase 1 commits the incident before committing its scan summary.
        # A different mix or a prior successful scan cannot settle this question.
        bound = datetime.fromisoformat(case["scan_bound"])
        return any(
            r["started"] == bound
            and all(
                r.get(MIXES[int(channel)]) in (REASONS | {"verified"}) - {"unknown"}
                for channel in case["channels"]
            )
            for r in self.scans(case)
        )

    def healthy_peers(self, case, active):
        bound = datetime.fromisoformat(case["scan_bound"])
        if not active or active[0]["started"] != bound:
            return None
        # A 'verified' scan can still have a review gap. Exclude any overlapping
        # incident, even if a later scan has since resolved it.
        affected = {
            r["channel"]
            for r in self.rows(
                """SELECT DISTINCT channel FROM investigation.incidents
            WHERE detected<=%s AND (resolved IS NULL OR resolved>%s)""",
                bound,
                instant(case["start"]),
            )
        }
        return sum(
            active[0][name] == "verified" and str(i) not in affected | set(case["channels"])
            for i, name in enumerate(MIXES)
        )

    def read(self, tool, case):
        if tool == "inspect_verification":
            writes = self.rows(
                "SELECT n FROM investigation.writes WHERE incident=ANY(%s)", case["members"]
            )
            return dict(
                confirmed=case["confirmed"],
                restored=case["restored"],
                applied=sum(w["n"] for w in writes),
                mismatch=int(case["state"] == "failed"),
            )
        if tool == "find_similar_incidents":
            rows = self.rows(
                """SELECT state,resolved FROM investigation.incidents
                WHERE channel=ANY(%s) AND reason=%s AND detected<%s ORDER BY detected DESC LIMIT 5""",
                case["channels"],
                case["reason"],
                instant(case["start"]),
            )
            return dict(
                Counter(
                    "unresolved"
                    if not r["resolved"] or r["resolved"].timestamp() > case["end"]
                    else "verified"
                    if r["state"] == "verified"
                    else "resolved"
                    for r in rows
                )
            )
        scans = self.scans(case)
        active = [s for s in scans if s["started"].timestamp() >= case["start"]]
        if tool == "inspect_history":
            counts = {
                r["decision"]: r["n"]
                for r in self.rows(
                    """SELECT decision,sum(n)::bigint AS n FROM investigation.decisions
                    WHERE incident=ANY(%s) GROUP BY decision""",
                    case["members"],
                )
            }
            errors = {s[MIXES[int(c)]] for s in active for c in case["channels"]} - {None}
            if case["state"] == "degraded":
                errors.add(case["reason"])
            data = dict(
                ambiguous=sum(v for k, v in counts.items() if k in CONFLICTS),
                conflict=int(case["reason"] in CONFLICTS or bool(errors & CONFLICTS)),
            )
            if "missing" in counts:
                data["missing"] = counts["missing"]
            if errors:
                data.update(
                    throttled=int("provider_throttled" in errors),
                    incomplete=int(bool(errors - {"verified", "open", None})),
                )
            return data
        if tool != "compare_channels":
            raise ValueError("invalid database tool")
        result = dict(runs=len(active), baseline_runs=len(scans) - len(active))
        for index, name in enumerate(MIXES):
            result[f"verified_{index}"] = sum(s[name] == "verified" for s in active)
            result[f"errors_{index}"] = sum(s[name] not in (None, "verified", "open") for s in active)
        if (peers := self.healthy_peers(case, active)) is not None:
            result["healthy_peers"] = peers
        coverage = self.rows("SELECT * FROM investigation.coverage")
        for row in coverage:
            for key, col in (("age", "last_success"), ("lag", "verified_to")):
                if row[col] and 0 <= (age := case["end"] - row[col].timestamp()) <= DAY * 7:
                    result[key + "_" + row["channel"]] = int(age)
        result["covered"] = sum("lag_" + c in result for c in "012")
        return result


# Metric queries only. Even a malformed Loki response cannot contribute a line.
POLL = 'radioparadise_collector_polls_total{job="app"}'
SUCCESS = 'radioparadise_collector_last_success_timestamp_seconds{job="app"}'
PROM = {
    "scrape": 'min_over_time(up{job="app"}[5m])',
    "samples": 'count_over_time(up{job="app"}[5m])',
    "uptime": 'process_uptime_seconds{job="app"}',
    "age": "time() - " + SUCCESS,
    "sample_age": "time() - timestamp(" + SUCCESS + ")",
    "poll": f"increase({POLL}[5m])",
    "pending": 'max_over_time(hikaricp_connections_pending{job="app"}[5m])',
}
QUERY = " or ".join(f'label_replace(({expr}), "signal", "{key}", "", "")' for key, expr in PROM.items())
LOGS = {
    "tracking": "Error tracking song on channel",
    "persistence": "DataAccessException|CannotCreateTransactionException|JDBCConnectionException|SQLTransientConnectionException",
    "timeouts": "Connection is not available, request timed out|connection acquisition timed out",
}


def request(host, port, path, params):
    conn = HTTPConnection(host, port, timeout=2)
    try:
        conn.request("GET", path + "?" + urlencode(params))
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("telemetry unavailable")
        data = response.read(65537)
        if len(data) > 65536:
            raise ValueError("response too large")
        payload = json.loads(data)
        if payload["status"] != "success" or payload.get("warnings"):
            raise ValueError("incomplete response")
        return payload["data"]
    finally:
        conn.close()


def collector(end, check):
    check()
    data = request("prometheus", 9090, "/api/v1/query", dict(query=QUERY, time=end, timeout="2s"))
    if data["resultType"] != "vector":
        return {}
    values = {}
    for row in data["result"]:
        labels = row["metric"]
        key = labels["signal"]
        if key not in PROM or labels.get("job") != "app":
            raise ValueError("unexpected metric")
        at, value = row["value"]
        value = float(value)
        if at != end or not math.isfinite(value) or value < 0:
            continue
        if key in ("poll", "age", "sample_age"):
            if key == "poll":
                key = labels["outcome"]
                if key not in ("success", "failure"):
                    continue
            if labels["channel"] not in ("0", "1", "2"):
                continue
            key += "_" + labels["channel"]
        if key in values:
            raise ValueError("ambiguous series")
        values[key] = value
    result = {}
    if values.get("samples", 0) >= 9 and values.get("scrape") in (0, 1):
        result["scrape"] = int(values["scrape"])
    for key in ("pending", "uptime"):
        if key in values:
            result[key] = min(1_000_000, int(values[key]))
    for c in "012":
        age = values.get("age_" + c, -1)
        if 0 <= age < end and values.get("sample_age_" + c, 999) <= 60:
            result["age_" + c] = min(1_000_000, int(age))
            label = "stale" if age > 180 else "fresh"
            result[label] = result.get(label, 0) + 1
        for key in ("success", "failure"):
            name = key + "_" + c
            if name in values:
                result[name] = round(values[name])
    for key in ("success", "failure"):
        if all(key + "_" + c in result for c in "012"):
            result[key] = sum(result[key + "_" + c] for c in "012")
    return result


def logs(end, check):
    buckets = {}
    for name, pattern in LOGS.items():
        check()
        query = 'sum(count_over_time({service="app"} |~ "(?i)' + pattern + '" [1m]))'
        data = request(
            "loki",
            3100,
            "/loki/api/v1/query_range",
            dict(query=query, start=(end - 240) * 10**9, end=end * 10**9, step=60, limit=5),
        )
        if data["resultType"] != "matrix":
            raise ValueError("unexpected logs")
        if len(data["result"]) > 1:
            raise ValueError("ambiguous log series")
        entries = {}
        for row in data["result"]:
            if row["metric"] or len(row["values"]) > 5:
                raise ValueError("unexpected log labels")
            for t, v in row["values"]:
                if not end - 300 < t <= end or (end - t) % 60 or t in entries or int(v) < 0:
                    raise ValueError("invalid bucket")
                if int(v):
                    entries[t] = int(v)
        buckets[name] = entries
    totals = {name: sum(entries.values()) for name, entries in buckets.items() if entries}
    if totals:
        totals["overlap"] = len(
            buckets["tracking"].keys() & buckets["persistence"].keys() & buckets["timeouts"].keys()
        )
    return totals


class Fenced(Exception):
    pass


def observe(db, case, tool, check):
    try:
        check()
        if tool == "inspect_collector":
            result = collector(case["end"], check)
        elif tool == "inspect_logs":
            result = logs(case["end"], check)
        else:
            result = db.read(tool, case)
        if not result or not valid_counts(tool, result):
            return "unavailable", {}
        return "observed", result
    except Fenced:
        raise
    except Exception:
        return "unavailable", {}
