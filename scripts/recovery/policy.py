"""Pure decisions on a single, covered, chronologically ordered channel."""

from collections import Counter
from dataclasses import dataclass
from datetime import timedelta

from .history import MINUTE, Broadcast, digest


@dataclass
class Gap:
    anchor: str
    rows: list[Broadcast]
    right: Broadcast | None
    reason: str
    fingerprint: str
    decisions: dict[str, str]

    @property
    def keys(self):
        return [b.key for b in self.rows if self.decisions[b.key] == "missing"]


def decide(gap, mode, lifetime, limit, remaining):
    if gap.reason in ("open", "settling"):
        return gap.reason
    if gap.reason != "confirmed" or lifetime > limit:
        return "review"
    if mode == "observe":
        return "proposal"
    if mode != "auto" or len(gap.keys) > remaining:
        return "deferred"
    return "apply"


def match(b, following, observations, conflict):
    if conflict:
        return conflict
    if not b.valid:
        return "invalid_metadata"
    # Count any play in either window as evidence, but accept a live match only
    # if it is uniquely inside both. A moved boundary also affects its neighbor.
    end = b.latest_end + MINUTE
    certain_end = b.earliest_end + MINUTE
    if following:
        end = min(end, following.latest)
        certain_end = min(certain_end, following.earliest)
    start = b.earliest

    # A verified import is pinned to its canonical broadcast. Do not also
    # attribute it to the preceding window when the station shifts it later.
    def belongs_to_next(row):
        return (
            following is not None
            and row["rp_source_key"] == following.key
            and row["observed_at"] == following.at
            and following.matches(row)
        )

    inside = [
        o for o in observations
        if o["channel"] == b.record["channel"]
        and start <= o["observed_at"] < end
        and not belongs_to_next(o)
    ]
    same = [o for o in inside if b.matches(o)]
    if len(inside) == len(same) == 1:
        if same[0]["rp_source_key"]:
            return "imported" if same[0]["rp_source_key"] == b.key else "ambiguous_event"
        if not b.latest <= same[0]["observed_at"] < certain_end:
            return "ambiguous_observation"
        return "matched_observation" if b.duration else "missing_duration"
    if inside or any(
        start - MINUTE <= o["observed_at"] < end + MINUTE and b.matches(o)
        for o in observations
    ):
        return "ambiguous_observation"
    if not b.duration:
        return "missing_duration"
    return "missing"


def classify(history, observations, conflicts, checkpoint, now, settle, start):
    events = Counter(b.event for b in history)
    times = Counter(b.at for b in history)
    decisions, gaps, pending, left = {}, [], [], None
    for index, b in enumerate(history):
        following = history[index + 1] if index + 1 < len(history) else None
        issue = conflicts.get(b.key)
        if events[b.event] > 1:
            issue = "ambiguous_event"
        elif times[b.at] > 1:
            issue = "ambiguous_broadcast_time"
        result = match(b, following, observations, issue)
        decisions[b.key] = result
        if result == "matched_observation" and b.duration:
            if pending:
                gaps.append(group(left, pending, b, decisions, checkpoint, now, settle, observations))
                pending = []
            left = b
        elif result not in ("imported", "matched_observation") and (left or b.latest >= start):
            if following or b.latest_end <= now or result != "missing":
                pending.append(b)
    if pending:
        gaps.append(group(left, pending, None, decisions, checkpoint, now, settle, observations))
    return decisions, gaps


def group(left, rows, right, decisions, checkpoint, now, settle, observations):
    start = left.earliest if left else rows[0].earliest
    stop = right.latest_end + MINUTE if right else now
    relevant = [
        tuple(str(v) for v in o.values())
        for o in observations
        if start - MINUTE <= o["observed_at"] < stop
    ]
    fingerprint = digest(
        [
            left.key if left else None,
            [b.key for b in rows],
            right.key if right else None,
            relevant,
            str(checkpoint),
        ]
    )
    reason = next((decisions[b.key] for b in rows if decisions[b.key] != "missing"), "confirmed")
    if not checkpoint or not left:
        reason = "untrusted_boundary"
    elif reason == "confirmed":
        if not right:
            reason = "open"
        elif right.latest > now - timedelta(minutes=settle):
            reason = "settling"
        elif checkpoint["rp_source_key"] or rows[-1].latest >= checkpoint["observed_at"]:
            reason = "unsafe_checkpoint"
        elif any(
            left.earliest <= o["observed_at"] < right.latest
            and not left.matches(o)
            and not o["rp_source_key"]
            for o in observations
        ):
            reason = "contradictory_observation"
    return Gap(left.key if left else "unanchored", rows, right, reason, fingerprint, decisions)
