"""One bounded reconciliation pass. Nothing saved by an earlier scan authorizes a write."""

import uuid
from datetime import timedelta

import psycopg
from psycopg.types.json import Jsonb

from . import config, mail, writer
from .config import Refused
from .db import guard, one, pulse, scalar
from .history import CHANNELS, Incomplete, PartialHistory, Provider
from .policy import decide


def save(db, channel, anchor, now, begin, end, state, reason):
    return one(
        db,
        """insert into recovery.incident(channel,anchor,detected,begin_at,end_at,state,reason)
                values(%s,%s,%s,%s,%s,%s,%s)
                on conflict(channel,anchor) where resolved is null do update
                set state=excluded.state,reason=excluded.reason,end_at=excluded.end_at,
                    attempts=recovery.incident.attempts+1
                returning *""",
        channel,
        anchor,
        now,
        begin,
        end,
        state,
        reason,
    )


def finish(db, cfg, item, mode, now, kind, reason):
    updated = one(
        db,
        """update recovery.incident set state=%s,reason=%s,
                     resolved=%s,checked=%s,restored=case when %s='verified' then confirmed else 0 end
                     where id=%s returning *""",
        kind,
        reason,
        now,
        now,
        kind,
        item["id"],
    )
    mail.notify(db, cfg, updated, kind, now, mode)


def readback(db, cfg, mode, now):
    for item in db.execute("select * from recovery.incident where state in ('unverified','failed')"):
        try:
            with db.transaction():
                db.execute("set transaction isolation level repeatable read")
                writer.verify(db, item)
                finish(db, cfg, item, mode, now, "verified", "exact_links_and_totals")
        except (Refused, ValueError, TypeError, KeyError):
            with db.transaction():
                failed = one(
                    db,
                    """update recovery.incident set state='failed',
                             reason='committed_readback_mismatch' where id=%s returning *""",
                    item["id"],
                )
                mail.notify(db, cfg, failed, "failed", now, mode)


def plan(db, cfg, mode, now, channel, gap, latest, remaining):
    with db.transaction():
        item = save(
            db,
            channel,
            gap.anchor,
            now,
            gap.rows[0].at,
            gap.right.at if gap.right else None,
            "pending",
            gap.reason,
        )
        confirmed = gap.reason == "confirmed"
        with db.cursor() as cursor:
            cursor.executemany(
                """insert into recovery.candidate as c
                   (incident,source_key,at_time,decision,evidence,confirmed_at) values(%s,%s,%s,%s,%s,%s)
                   on conflict(incident,source_key) do update set decision=excluded.decision,
                   confirmed_at=coalesce(c.confirmed_at,excluded.confirmed_at)""",
                [
                    (
                        item["id"],
                        b.key,
                        b.at,
                        gap.decisions[b.key],
                        Jsonb(b.record),
                        now if confirmed else None,
                    )
                    for b in gap.rows
                ],
            )
        lifetime = scalar(
            db,
            "select count(*) from recovery.candidate where incident=%s and confirmed_at is not null",
            item["id"],
        )
        action = decide(gap, mode, lifetime, cfg.limit, remaining)
        reason = "incident_limit" if lifetime > cfg.limit else gap.reason
        if action in ("proposal", "apply"):
            try:
                for broadcast in gap.rows:
                    writer.existing_song(db, channel, broadcast)
            except Refused as error:
                action, reason = "review", str(error)
        if action == "open" and len(gap.rows) >= 2 and sustained(item, now, cfg):
            action = "outage"
        item = one(
            db,
            """update recovery.incident set state=%s,reason=%s,confirmed=%s,
                         approved=%s,digest=%s,checkpoint=%s where id=%s returning *""",
            action,
            reason,
            lifetime,
            gap.keys,
            gap.fingerprint,
            Jsonb(writer.tuple_json(latest)) if latest else None,
            item["id"],
        )
        if action in ("review", "outage", "proposal"):
            mail.notify(db, cfg, item, action, now, mode)
        return item


def sustained(item, now, cfg):
    return item["attempts"] >= 2 and now - item["detected"] >= timedelta(minutes=cfg.alert)


def channel_scan(db, cfg, provider, control, channel, now, remaining, check):
    mode = control["mode"]
    window = now - timedelta(hours=cfg.hours)
    water = one(
        db,
        """insert into recovery.coverage(channel,required_from) values(%s,%s)
                    on conflict(channel) do update set channel=excluded.channel returning *""",
        channel,
        window,
    )
    pending = db.execute(
        "select * from recovery.incident where channel=%s and resolved is null", (channel,)
    ).fetchall()
    if any(i["state"] in ("failed", "unverified") for i in pending):
        raise Incomplete("pending_verification")
    start = min(window, water["verified_to"] or water["required_from"])
    for item in pending:
        if item["anchor"] != "coverage":
            start = min(start, item["begin_at"] - timedelta(minutes=30))
    try:
        history = provider.history(channel, start, now, water["cache"])
    except PartialHistory as partial:
        check()
        # Resume via a validated overlap. No verified watermark moves on a partial response.
        db.execute(
            "update recovery.coverage set cache=%s where channel=%s",
            (Jsonb([b.cache_record() for b in partial.rows]), channel),
        )
        raise
    check()
    with db.transaction():
        db.execute("set transaction isolation level repeatable read")
        latest, (_, gaps) = writer.snapshot(db, channel, history, now, cfg, start)
    active = set()
    if not latest and not gaps:
        raise Incomplete("empty_channel")
    for gap in gaps:
        check()
        active.add(gap.anchor)
        item = plan(db, cfg, mode, now, channel, gap, latest, remaining[0])
        if item["state"] != "apply":
            continue
        check()
        cfg.credentials()
        try:
            writer.apply(db, cfg, control["revision"], item, history, now, start)
        except (
            Refused,
            psycopg.IntegrityError,
            psycopg.errors.LockNotAvailable,
            psycopg.errors.QueryCanceled,
        ) as error:
            # Only known rollback outcomes. A lost COMMIT acknowledgement goes to readback.
            with db.transaction():
                reason = str(error) if isinstance(error, Refused) else "transaction_rolled_back"
                failed = one(
                    db,
                    """update recovery.incident set state='review',reason=%s
                             where id=%s returning *""",
                    reason,
                    item["id"],
                )
                mail.notify(db, cfg, failed, "review", now, mode)
            continue
        remaining[0] -= len(gap.keys)
        readback(db, cfg, mode, now)
        if scalar(db, "select state from recovery.incident where id=%s", item["id"]) != "verified":
            raise Incomplete("pending_verification")
    with db.transaction():
        for item in pending:
            if item["anchor"] not in active and (
                item["anchor"] in ("unanchored", "coverage")
                or any(b.key == item["anchor"] for b in history)
            ):
                finish(
                    db,
                    cfg,
                    item,
                    mode,
                    now,
                    "resolved",
                    "reconciled",
                )
        db.execute(
            """update recovery.coverage set verified_to=%s,last_success=%s,
                      error=null,cache=%s where channel=%s""",
            (history[-1].earliest, now, Jsonb([b.cache_record() for b in history]), channel),
        )
    if any(g.reason == "open" for g in gaps):
        return "open"
    return "verified"


def scan(db, cfg, control, stop, ready, startup=False):
    now = config.now()
    revision, mode = control["revision"], control["mode"]

    def check():
        if stop.is_set():
            raise Refused("Stopping")
        guard(db, revision)
        pulse(db, cfg)

    def throttle(seconds):
        # Retry-After is relative to receipt, potentially many pages into the scan.
        deadline = config.now() + timedelta(seconds=seconds)
        db.execute("update recovery.runtime set retry_after=%s", (deadline,))

    provider = Provider(check, stop.wait, throttle)
    remaining = [cfg.limit]
    with db.transaction():
        runtime = one(db, "select * from recovery.runtime for update")
        token = runtime["requested"] or uuid.uuid4()
        manual = bool(runtime["requested"])
        early = runtime["next_scan"] and runtime["next_scan"] > now
        kind = "manual" if manual else "startup" if early and startup else "scheduled"
        next_at = runtime["next_scan"] if manual or early else now + timedelta(seconds=cfg.interval)
        db.execute(
            "update recovery.runtime set running=%s,requested=null,next_scan=%s", (token, next_at)
        )
        db.execute(
            "insert into recovery.runs(id,started,mode,kind) values(%s,%s,%s,%s)",
            (token, now, mode, kind),
        )
    results = {}
    check()
    readback(db, cfg, mode, now)
    # Committed outcomes can be delivered immediately. Hold proposals and stale
    # weekly reports until the initial refresh has reconciled them.
    if not ready:
        ready.update(revision=revision, refreshing=True)
    for channel in CHANNELS:
        check()
        try:
            if runtime["retry_after"] and now < runtime["retry_after"]:
                raise Incomplete("provider_throttled")
            results[channel] = channel_scan(db, cfg, provider, control, channel, now, remaining, check)
        except Incomplete as error:
            results[channel] = str(error)
            with db.transaction():
                db.execute(
                    "update recovery.coverage set error=%s where channel=%s", (str(error), channel)
                )
                item = save(
                    db,
                    channel,
                    "coverage",
                    now,
                    now - timedelta(hours=cfg.hours),
                    now,
                    "degraded",
                    str(error),
                )
                if sustained(item, now, cfg) or str(error) in ("changed_source", "archive_disagrees"):
                    mail.notify(db, cfg, item, "degraded", now, mode)
    check()
    ok = all(v == "verified" for v in results.values())
    with db.transaction():
        db.execute(
            "update recovery.runs set state=%s,finished=%s,channels=%s where id=%s",
            ("complete" if ok else "incomplete", config.now(), Jsonb(results), token),
        )
        db.execute(
            """update recovery.runtime set running=null,
                      last_success=case when %s then %s else last_success end""",
            (ok, now),
        )
        db.execute("select recovery.prune()")
    return {"run": str(token), "channels": results, "inserted": cfg.limit - remaining[0]}
