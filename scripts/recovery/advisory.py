"""Shared, dependency-free evidence vocabulary. No planner or delivery code."""

import json
from hashlib import sha256

UNKNOWN = "insufficient_evidence"
POOL = "pool_pressure"
HISTORY = "history_impaired"
LOCAL = "localized_conflict"
CRITICAL = "committed_mismatch"
BLOCKED = "policy_blocker"
CAUSES = {
    UNKNOWN: "Cause unknown",
    POOL: "Likely database connection pressure",
    HISTORY: "History verification impaired",
    LOCAL: "Localized identity conflict",
    CRITICAL: "Committed change unverified, cause unknown",
    BLOCKED: "Automatic repair blocked by policy",
}
CHECKS = {
    UNKNOWN: "Compare collector scrape health with the matching recovery run.",
    POOL: "Inspect Hikari connection waits and database availability in this interval.",
    HISTORY: "Check the recovery coverage watermark and throttle status. Missing count unknown.",
    LOCAL: "Compare the conflicting station identity with the original observation.",
    CRITICAL: "Inspect committed links and song totals against the checkpoint. Do not repeat the write.",
    BLOCKED: "Inspect the recorded blocker and the original observations.",
}
CONFLICTS = frozenset(
    """
    changed_source archive_disagrees ambiguous_event ambiguous_broadcast_time
    ambiguous_observation conflicting_metadata inconsistent_link unmapped_import
    contradictory_observation aggregate_or_identity_drift
""".split()
)
REASONS = CONFLICTS | frozenset(
    """
    open committed_readback_mismatch incident_limit untrusted_boundary unsafe_checkpoint
    invalid_metadata missing_duration previous_rejection stale_plan transaction_rolled_back
    provider_throttled provider_unavailable provider_budget request_refused invalid_response
    oversize_or_truncated insufficient_history invalid_history unordered_time duplicate_boundary
    stale_history row_limit source_hole coverage_limit observation_limit inconsistent_channel
    archive_limit unidentified_rejection pending_verification empty_channel confirmed unknown
""".split()
)
STATES = ("outage", "degraded", "review", "failed")
TOOLS = {
    "inspect_collector": "Scrape, uptime, mix freshness, poll counts and pool waits in the incident interval",
    "inspect_logs": "Overlapping persistence and connection timeout counts in the same five minutes",
    "inspect_history": "Throttle and identity conflicts, coverage and candidate counts",
    "compare_channels": "Scan outcomes and coverage across all three mixes and preceding baseline",
    "inspect_verification": "Confirmed, committed and restored counts and readback failure",
    "find_similar_incidents": "Prior comparable incidents. Context only, never proof",
}
# All remote observations are counts or flags. Missing keys mean unknown.
FIELDS = {
    "inspect_collector": {"scrape", "stale", "fresh", "success", "failure", "pending", "uptime"},
    "inspect_logs": {"persistence", "timeouts", "overlap", "tracking"},
    "inspect_history": {"throttled", "incomplete", "conflict", "missing", "ambiguous"},
    "compare_channels": {"runs", "baseline_runs", "healthy_peers", "covered"}
    | {f"{name}_{c}" for name in ("verified", "errors", "age", "lag") for c in "012"},
    "inspect_verification": {"confirmed", "applied", "restored", "mismatch"},
    "find_similar_incidents": {"resolved", "verified", "unresolved"},
}
for channel in "012":
    FIELDS["inspect_collector"].update(f"{key}_{channel}" for key in ("age", "success", "failure"))


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def number(value, high=1_000_000, low=0):
    return type(value) is int and low <= value <= high


def valid_counts(tool, data):
    return (
        tool in FIELDS
        and type(data) is dict
        and data.keys() <= FIELDS[tool]
        and all(
            number(
                n,
                1
                if k in {"scrape", "throttled", "incomplete", "conflict", "mismatch"}
                else 3
                if k in {"fresh", "stale", "healthy_peers", "covered"}
                else 1_000_000,
            )
            for k, n in data.items()
        )
    )


def eligible(state, reason, escalated):
    return (
        state in ("outage", "review")
        or state == "failed"
        and reason == "committed_readback_mismatch"
        or state == "degraded"
        and (escalated or reason in ("changed_source", "archive_disagrees"))
    )


def baseline(state, reason):
    if state == "failed" and reason == "committed_readback_mismatch":
        return CRITICAL
    if (
        state == "review"
        and reason not in CONFLICTS
        or state == "degraded"
        and (reason.endswith("_limit") or reason in ("pending_verification", "provider_budget"))
    ):
        return BLOCKED
    return UNKNOWN


def signature(items):
    """Exclude mutable scan counters, heartbeat, window drift and message text."""
    return digest(
        [
            [r[k] for k in ("id", "channel", "state", "reason", "confirmed", "restored")]
            for r in sorted(items, key=lambda r: r["id"])
        ]
    )


def supported(cause, state, reason, facts):
    """Evaluate only cited, time-aligned facts. Repeat this check in the mail process."""
    if cause in (CRITICAL, BLOCKED):
        return cause == baseline(state, reason)
    if cause == UNKNOWN:
        return True
    if baseline(state, reason) != UNKNOWN:
        return False
    collector = facts.get("inspect_collector", {})
    logs = facts.get("inspect_logs", {})
    history = facts.get("inspect_history", {})
    peers = facts.get("compare_channels", {})
    if cause == POOL:
        overlap = logs.get("overlap", 0)
        return (
            state == "outage"
            and collector.get("scrape") == 1
            and collector.get("uptime", 0) > 180
            and collector.get("stale") == 3
            and collector.get("failure", 0) > 0
            and not collector.get("fresh")
            and 0
            < overlap
            <= min(logs.get("persistence", 0), logs.get("timeouts", 0), logs.get("tracking", 0), 5)
        )
    if cause == HISTORY:
        return (
            state in ("outage", "degraded")
            and collector.get("scrape") == 1
            and collector.get("fresh") == 3
            and not collector.get("stale")
            and collector.get("success", 0) > 0
            and history.get("throttled") == history.get("incomplete") == 1
        )
    if cause == LOCAL:
        return (
            state in ("review", "degraded")
            and reason in CONFLICTS
            and history.get("conflict") == 1
            and peers.get("healthy_peers") == 2
        )
    return False


def contradicted(cause, facts):
    collector = facts.get("inspect_collector", {})
    history = facts.get("inspect_history", {})
    if cause in (POOL, HISTORY) and collector.get("scrape") == 0:
        return True
    if cause == POOL:
        return bool(collector.get("fresh") or history.get("throttled") or history.get("conflict"))
    if cause == HISTORY:
        return bool(
            collector.get("stale")
            or facts.get("inspect_logs", {}).get("overlap")
            or history.get("conflict")
        )
    if cause == LOCAL:
        return bool(collector.get("stale") == 3 or history.get("throttled"))
    return False
