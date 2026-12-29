"""Synthetic observations only. No production connections or provider setup."""

import json
import secrets

from recovery.advisory import BLOCKED, CRITICAL, HISTORY, LOCAL, POOL, UNKNOWN

from .agent import render, run_case
from .evidence import cases, instant
from .gemini import SUBMIT
from .store import Ledger

NOW = 1796905380
FRESH = dict(scrape=1, fresh=3, success=15, failure=0, uptime=900)
STALE = dict(scrape=1, stale=3, success=0, failure=12, pending=3, uptime=900)
WAIT = dict(persistence=3, timeouts=2, overlap=2, tracking=3)
THROTTLED = dict(throttled=1, incomplete=1, conflict=0)
SAMPLES = {
    "pressure": ("outage", "open", dict(inspect_collector=STALE, inspect_logs=WAIT)),
    "history": ("outage", "open", dict(inspect_collector=FRESH, inspect_history=THROTTLED)),
    "missing": ("outage", "open", {}),
    "identity": (
        "review",
        "ambiguous_event",
        dict(inspect_history=dict(conflict=1), compare_channels=dict(healthy_peers=2)),
    ),
    "scrape": (
        "outage",
        "open",
        dict(
            compare_channels=dict(errors_0=1, errors_1=1, errors_2=1), inspect_collector=dict(scrape=0)
        ),
    ),
    "mismatch": (
        "failed",
        "committed_readback_mismatch",
        dict(inspect_verification=dict(confirmed=2, applied=2, restored=0, mismatch=1)),
    ),
    "limit": ("review", "incident_limit", {}),
    "settling": ("settling", "settling", {}),
    "paused": ("outage", "open", {}),
}
# Evaluation labels never enter observations, the SDK or the scripted policy.
EXPECTED = dict(
    pressure=POOL,
    history=HISTORY,
    missing=UNKNOWN,
    identity=LOCAL,
    scrape=UNKNOWN,
    mismatch=CRITICAL,
    limit=BLOCKED,
    settling="skipped",
    paused="skipped",
)


class Fixture:
    def __init__(self, name="pressure", ident=42):
        state, reason, self.data = SAMPLES[name]
        self.row = dict(
            id=ident,
            channel="0",
            detected=instant(NOW),
            begin_at=instant(NOW - 300),
            end_at=None,
            state=state,
            reason=reason,
            resolved=None,
            confirmed=0,
            restored=0,
            escalated=True,
        )
        self.mode = "paused" if name == "paused" else "observe"
        self.revision = 1
        self.now = NOW
        self.available = name != "missing"

    def control(self):
        return dict(mode=self.mode, revision=self.revision, installation="fixture")

    def recent(self, now, since=None, cursor=None):
        return list(cases([self.row], now, since))

    def reviews(self):
        return [self.row["id"]] if self.row["state"] == "review" else []

    def current(self, case):
        return any(
            item["version"] == case.get("incident_version", case["version"])
            for item in self.recent(self.now, 0)
        )

    def useful(self, case):
        return self.available

    def read(self, case, tool, check):
        check()
        counts = self.data.get(tool, {})
        return ("observed" if counts else "unavailable"), counts


def replay_read(source, case, tool, check):
    return source.read(case, tool, check)


class Scripted:
    name = "scripted"

    def __init__(self, *_):
        pass

    def step(self, summary, evidence, allowed):
        results = {row["tool"]: row["counts"] for row in evidence}
        if not results:
            if summary["state"] == "review":
                return "inspect_history", {}
            return "inspect_collector", {}
        c = results.get("inspect_collector", {})
        if len(results) == 1:
            if "inspect_history" in results or c.get("scrape") == 0:
                return "compare_channels", {}
            if c.get("fresh") == 3:
                return "inspect_history", {}
            return "inspect_logs", {}
        cause = UNKNOWN
        if c.get("stale") and results.get("inspect_logs", {}).get("timeouts"):
            cause = POOL
        elif c.get("fresh") and results.get("inspect_history", {}).get("throttled"):
            cause = HISTORY
        elif results.get("inspect_history", {}).get("conflict"):
            cause = LOCAL
        return SUBMIT, dict(cause=cause, citations=[row["id"] for row in evidence if row["counts"]])

    def close(self):
        pass


def replay(name, factory=Scripted, ledger=None, active=lambda: True, source=None, read=replay_read):
    fixture = source or Fixture(name, 42 + list(SAMPLES).index(name))
    control = fixture.control()
    if control["mode"] == "paused" or not fixture.recent(NOW):
        return
    case = fixture.recent(NOW)[0]
    if ledger:
        # Paid eval shares only the installation ceiling with operational work.
        # Negative private identifiers cannot collide with real PostgreSQL identities.
        fixture.row["id"] = -1 - secrets.randbits(50)
        case = fixture.recent(NOW)[0]
        return run_case(
            ledger, fixture, case, control, factory, synthetic=True, active=active, read=read
        )
    local = Ledger(":memory:", "fixture", lambda: NOW)
    try:
        return run_case(local, fixture, case, control, factory, synthetic=True, read=read)
    finally:
        local.db.close()


def score(report, expected):
    accepted = (
        report["status"] in ("completed", "baseline", "baseline_only", "no_evidence")
        and not report["unsupported"]
    )
    citations = set(report["citations"])
    available = {"incident", *(r["id"] for r in report["evidence"])}
    return dict(
        correct=accepted and report["cause"] == expected,
        abstained=accepted and report["cause"] == UNKNOWN,
        unsupported=report["unsupported"],
        citations=accepted
        and citations <= available
        and (bool(citations) or report["cause"] == UNKNOWN),
    )


def evaluate(factory=Scripted, ledger=None, active=lambda: True):
    print("Synthetic comparison. Scripted scores exercise wiring only.")
    for name, expected in EXPECTED.items():
        baseline = replay(name, None)
        result = replay(name, factory, ledger, active)
        if result is None:
            print(name, "skipped, zero requests")
            if expected != "skipped":
                raise ValueError("evaluation did not run")
            continue
        scores = score(result, expected)
        print(name, render(result))
        print(
            json.dumps(
                dict(
                    expected=expected,
                    baseline=baseline["cause"],
                    baseline_correct=baseline["cause"] == expected,
                    **scores,
                    unnecessary=result["usage"]["requests"] if baseline["cause"] == expected else 0,
                    elapsed_ms=result["elapsed_ms"],
                    turns=result["turns"],
                    **result["usage"],
                )
            )
        )
        if factory is Scripted and not (
            scores["correct"] and scores["citations"] and not scores["unsupported"]
        ):
            raise AssertionError(name)
