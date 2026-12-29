"""Host-owned action loop, independent grounding and final fencing."""

import re
import secrets
import signal
import threading
import time
from contextlib import contextmanager

from recovery.advisory import (
    BLOCKED,
    CAUSES,
    CHECKS,
    CRITICAL,
    HISTORY,
    LOCAL,
    POOL,
    TOOLS,
    UNKNOWN,
    baseline,
    contradicted,
    digest,
    supported,
    valid_counts,
)

from .evidence import Fenced, instant, observe
from .gemini import LABELS, SUBMIT, Denied, Transient
from .store import Limit


class Deadline(BaseException):
    pass


@contextmanager
def deadline(seconds):
    # Production runs one foreground case. This also bounds DNS, slow streams and SDK work.
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def expired(*_):
        raise Deadline

    old = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)


def public_observation(row):
    if not re.fullmatch("[a-f0-9]{12}", row["id"]):
        raise ValueError("invalid handle")
    if not valid_counts(row["tool"], row["counts"]) or row["status"] not in ("observed", "unavailable"):
        raise ValueError("invalid counts")
    return {k: row[k] for k in ("id", "tool", "status", "counts")}


def validate(action, allowed, ids):
    name, args = action
    if name not in allowed or type(args) is not dict:
        raise ValueError("action")
    if name != SUBMIT:
        if args:
            raise ValueError("arguments")
        return
    if set(args) != {"cause", "citations"} or args["cause"] not in LABELS:
        raise ValueError("assessment")
    refs = args["citations"]
    if (
        type(refs) is not list
        or len(refs) > 5
        or not all(type(k) is str and k in ids for k in refs)
        or len(refs) != len(set(refs))
    ):
        raise ValueError("citations")


def assess(case, rows, cause, refs):
    facts, cited = {}, {}
    for row in rows:
        if (
            row["version"] != case["version"]
            or row["end"] != case["end"]
            or row["start"] != case["start"]
            or not valid_counts(row["tool"], row["counts"])
        ):
            raise ValueError("stale evidence")
        if row["status"] == "observed":
            facts[row["tool"]] = row["counts"]
            if row["id"] in refs:
                cited[row["tool"]] = row["counts"]
    required = {
        POOL: {"inspect_collector", "inspect_logs"},
        HISTORY: {"inspect_collector", "inspect_history"},
        LOCAL: {"inspect_history", "compare_channels"},
    }
    unsupported = (
        not supported(cause, case["state"], case["reason"], cited)
        or contradicted(cause, facts)
        or cause in required
        and (set(cited) != required[cause] or len(refs) != len(cited))
    )
    if unsupported:
        cause = UNKNOWN
    return cause, unsupported


def run_case(
    ledger,
    source,
    case,
    control,
    factory=None,
    *,
    active=lambda: True,
    synthetic=False,
    sleep=time.sleep,
    read=observe,
):
    if control["mode"] not in ("auto", "observe") or not active():
        return
    cause = baseline(case["state"], case["reason"])
    case = dict(case, control_revision=control["revision"])
    if cause == UNKNOWN and not any(j["version"] == case["version"] for j in ledger.jobs(case["id"])):
        if not source.useful(case):
            # A committed incident can precede its completed run. Persist that
            # decision separately so the first relevant observation can qualify.
            case["incident_version"] = case["version"]
            case["version"] = digest([case["version"], "no_evidence"])
    epoch = case.get("generation")
    rows = ledger.claim(case)
    if rows is None:
        return
    previous = next(j["spent"] for j in ledger.jobs(case["id"]) if j["version"] == case["version"])
    started = time.monotonic()
    remaining = ledger.budget(case)
    stop = started + remaining["ms"] / 1000
    planner, path, status = None, "baseline", "baseline"
    refs, unsupported, turns = [], False, 0

    def check():
        try:
            ledger.check(case)
            if (
                case.get("generation") != epoch
                or case["control_revision"] != control["revision"]
                or not active()
                or source.control() != control
                or not source.current(case)
            ):
                raise Fenced
        except Exception:
            raise Fenced from None
        if time.monotonic() >= stop:
            raise Limit

    def checkpoint(reading=False):
        # Cap each uninterrupted operation at 12s, and the whole job at the
        # remaining lifetime allowance. Include time already charged after a crash.
        left = stop - time.monotonic()
        if left <= 0:
            raise Limit
        duration = min(left, 12)
        if threading.current_thread() is threading.main_thread():
            signal.setitimer(signal.ITIMER_REAL, duration)
        ledger.checkpoint(case, previous + remaining["ms"] - int((left - duration) * 1000), reading)

    def reserve(model):
        check()
        return ledger.reserve(case, model, synthetic)

    def observe_one(tool):
        check()
        checkpoint(reading=True)
        outcome, counts = read(source, case, tool, check)
        check()
        if not valid_counts(tool, counts):
            raise ValueError("untrusted evidence")
        provider = {"inspect_collector": "Prometheus", "inspect_logs": "Loki"}.get(tool, "PostgreSQL")
        rows.append(
            dict(
                id=secrets.token_hex(6),
                version=case["version"],
                tool=tool,
                status=outcome,
                counts=dict(counts),
                start=case["start"],
                end=case["end"],
                at=ledger.now(),
                source=provider,
                coverage="partial" if not counts else "window",
            )
        )
        ledger.save(case, rows)

    try:
        with deadline(max(0.001, stop - started)):
            checkpoint()
            check()
            if cause == CRITICAL:
                if not rows and remaining["reads"]:
                    observe_one("inspect_verification")
                refs = [r["id"] for r in rows]
            elif cause == BLOCKED:
                pass
            elif "incident_version" in case or not source.useful(case):
                status = "no_evidence"
            elif not factory:
                status = "baseline_only"
            elif ledger.get("suspended"):
                status = "suspended"
            elif (
                not min(remaining["requests"], remaining["daily"])
                or not remaining["reads"]
                and not rows
            ):
                status = "limited"
            else:
                check()
                planner = factory(reserve, ledger.usage)
                path = planner.name
                summary = dict(
                    state=case["state"],
                    reason=case["reason"],
                    mixes=len(case["channels"]),
                    window_seconds=300,
                    baseline_seconds=300,
                )
                retries = 0
                while True:
                    check()
                    budget = ledger.budget(case)
                    if not budget["requests"] or not budget["daily"] or turns >= 6:
                        raise Limit
                    used = {r["tool"] for r in rows}
                    allowed = [t for t in TOOLS if t not in used and budget["reads"]]
                    allowed.append(SUBMIT)
                    turns += 1
                    checkpoint()
                    try:
                        action = planner.step(summary, [public_observation(r) for r in rows], allowed)
                    except Transient as error:
                        delay = max(2**retries, error.args[0])
                        if (
                            retries >= 2
                            or delay > 10
                            or delay >= stop - time.monotonic()
                            or not min(ledger.budget(case)[k] for k in ("requests", "daily"))
                        ):
                            raise Limit from None
                        checkpoint()
                        sleep(delay)
                        retries += 1
                        continue
                    check()
                    try:
                        validate(action, allowed, {r["id"] for r in rows})
                    except (TypeError, ValueError, KeyError):
                        unsupported = action[0] == SUBMIT
                        raise
                    name, args = action
                    if name == SUBMIT:
                        refs = args["citations"]
                        cause, unsupported = assess(case, rows, args["cause"], refs)
                        status = "unsupported" if unsupported else "completed"
                        break
                    observe_one(name)
    except Denied:
        ledger.set("suspended", True)
        status = "denied"
    except (Deadline, Limit):
        status = "limited"
    except Fenced:
        status = "superseded"
    except Exception:
        status = "failed" if planner else "configuration_error"
    finally:
        if planner:
            planner.close()
    try:
        check()
    except Fenced:
        status = "superseded"
    except Limit:
        status = "limited"
    if cause == CRITICAL and status != "superseded":
        status = "baseline"
    elif status not in ("completed", "baseline", "unsupported"):
        cause = UNKNOWN
    counts = ledger.counts(case)
    elapsed = min(remaining["ms"], int((time.monotonic() - started) * 1000))
    budget = ledger.budget(case)
    budget["ms"] = max(0, remaining["ms"] - elapsed)
    elapsed += previous
    contrary = [
        r["id"]
        for r in rows
        if r["counts"].get("scrape") == 0 or (cause != HISTORY and r["counts"].get("fresh") == 3)
    ]
    missing = [r["tool"] for r in rows if r["status"] == "unavailable"]
    if status == "no_evidence":
        missing.append("no discriminating observations in the incident window")
    elif cause == UNKNOWN and not missing:
        missing.append("corroborating evidence in the same interval")
    if contrary and cause == UNKNOWN:
        missing.append("healthy scrape coverage to distinguish interruption from collector failure")
    report = dict(
        case=case,
        symptom_evidence="incident",
        question="collector_or_history" if cause == UNKNOWN else "answered",
        rationale={
            POOL: "Stale polls on all mixes with healthy scrapes and concurrent persistence and wait errors.",
            HISTORY: "Fresh polls on all mixes despite throttled, incomplete station history.",
            LOCAL: "One identity dispute while both peers verified coverage.",
            CRITICAL: "Phase 1 recorded a committed change that failed independent readback.",
            BLOCKED: "Phase 1 withheld automatic repair under the recorded rule.",
            UNKNOWN: "The observed signals do not establish a cause.",
        }[cause],
        revision=control["revision"],
        mode=control["mode"],
        utc_window=[instant(case[k]).isoformat() for k in ("start", "end")],
        symptom=case["state"],
        observation=case["reason"],
        cause=cause,
        explanation=CAUSES[cause],
        citations=refs,
        counterevidence=contrary,
        observed_at=instant(ledger.now()).isoformat(),
        incident_evidence=dict(
            id="incident",
            source="PostgreSQL",
            version=case["version"],
            detected=instant(case["detected"]).isoformat(),
            state=case["state"],
            reason=case["reason"],
        ),
        missing=missing,
        alternative={
            POOL: "upstream poll failure",
            HISTORY: "earlier live collection interruption",
            LOCAL: "station timestamp ambiguity",
            UNKNOWN: "telemetry interruption",
        }.get(cause, "cause unestablished"),
        check=CHECKS[cause],
        evidence=rows,
        status=status,
        unsupported=unsupported,
        planner=path,
        turns=turns,
        usage=counts,
        elapsed_ms=elapsed,
        remaining=budget,
        synthetic=synthetic,
        at=ledger.now(),
    )
    if cause in (CRITICAL, BLOCKED):
        report["citations"] = ["incident", *refs]
    if cause not in CAUSES or not set(report["citations"]) <= {"incident", *(r["id"] for r in rows)}:
        raise ValueError("ungrounded report")
    ledger.finish(case, report)
    return report


def render(report):
    case = report["case"]
    trace = " -> ".join(r["tool"] for r in report["evidence"]) or "local decision"
    return (
        f"RP-{case['id']:04} [{report['planner']}, {report['status']}] "
        f"{case['state']} ({case['reason']}) | {trace}\n"
        f"{report['explanation']}. {report['check']} "
        f"Provider attempts {report['usage']['requests']}."
    )
