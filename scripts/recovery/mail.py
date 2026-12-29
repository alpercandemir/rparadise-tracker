"""Only the dispatcher performs delivery. No transaction spans a provider request."""

import random
import smtplib
import ssl
from datetime import timedelta, timezone
from email.message import EmailMessage

from . import config, formexpress, mail_http
from .config import Refused
from .db import admitted, guard, one, scalar
from .history import CHANNELS, digest


def smtp(cfg, message=None, check=None):
    password = cfg.credentials()
    with smtplib.SMTP(cfg.host, cfg.port, timeout=8) as server:
        server.starttls(context=ssl.create_default_context())
        server.login(cfg.user, password)
        if message:
            if check:
                check()
            server.send_message(message)


def probe(cfg):
    if cfg.provider != "smtp":
        cfg.credentials()
        try:
            formexpress.prepare()
        except mail_http.Rejected as error:
            if not cfg.use_smtp:
                raise Refused("Auto blocked. Check mail provider availability or use observe") from error
        if not cfg.use_smtp:
            return
    try:
        smtp(cfg)
    except (OSError, smtplib.SMTPException) as error:
        raise Refused("Auto blocked. Check SMTP TLS and login or select recovery:observe") from error


def transmit(cfg, subject, body, token, check):
    """Send once. Recheck the control revision before each external operation."""
    cfg.credentials()
    check()
    if cfg.provider != "smtp":
        try:
            formexpress.send(cfg.to, subject, body, check)
            return "000form", None
        except mail_http.Rejected:
            if not cfg.use_smtp:
                raise
            check()
    message = EmailMessage()
    message["To"], message["From"] = cfg.to, cfg.sender
    message["Subject"] = subject
    message["Message-ID"] = "<" + token + "@rp-recovery.invalid>"
    if cfg.host == "smtp.resend.com":
        message["Resend-Idempotency-Key"] = token
    message.set_content(body)
    smtp(cfg, message, check=check)
    return "smtp", None


def enqueue(db, token, kind, title, body, now, incident=None):
    db.execute(
        """insert into recovery.outbox(token,incident,kind,subject,body,created,due)
                  values(%s,%s,%s,%s,%s,%s,%s) on conflict do nothing""",
        (token, incident, kind, "[Radio Paradise] " + title, body[:3500], now, now),
    )


def stamp(instant, cfg):
    if not instant:
        return "unknown"
    return instant.astimezone(cfg.zone).isoformat(timespec="seconds")


def notify(db, cfg, item, kind, now, mode):
    ident = item["id"]
    prior = scalar(
        db, "select exists(select from recovery.outbox where incident=%s and sent is not null)", ident
    )
    if kind == "resolved" and not prior:
        return
    title = {
        "verified": f"Recovered • {item['restored']} plays",
        "resolved": "Resolved",
        "review": "Action required",
        "proposal": "Observe proposal",
        "outage": "Collection interrupted",
        "degraded": "Monitoring degraded",
        "failed": "Verification failed",
    }[kind]
    if kind == "verified" and prior:
        title = "Resolved • " + title
    tracks = db.execute(
        """select evidence->'data' as song from recovery.candidate
                           where incident=%s order by at_time limit 4""",
        (ident,),
    ).fetchall()
    sample = []
    for row in tracks:
        song = row["song"]
        label = f"{song.get('artist', '')} — {song.get('title', '')}"
        sample.append("".join(c if c.isprintable() else " " for c in label[:100]))
    action = {
        "verified": "No action needed",
        "resolved": "No action needed",
        "outage": "Check collector freshness. Waiting for a later observation.",
        "degraded": "Check RP history availability and coverage.",
        "failed": "Pause and reconcile the committed keys against the incident.",
        "proposal": "Inspect the proposal before enabling automatic repair.",
    }.get(kind, "Inspect the incident and original observations. Do not replay it.")
    known = kind in ("verified", "proposal") or item["confirmed"] > 0
    missing = item["confirmed"] if known else "unknown"
    outstanding = (
        0 if kind in ("resolved", "verified") else missing if known and kind != "failed" else "unknown"
    )
    restored = "unknown" if kind == "failed" else item["restored"]
    lines = [
        f"RP-{ident:04d} • {CHANNELS[item['channel']]} • {mode}",
        f"Interval [{stamp(item['begin_at'], cfg)}, {stamp(item['end_at'], cfg)})",
        f"UTC [{item['begin_at']}, {item['end_at'] or 'unknown'})",
        f"Detected {stamp(item['detected'], cfg)}. Verified {stamp(item['checked'], cfg)}.",
        f"Confirmed missing {missing}. Restored {restored}. Unresolved {outstanding}.",
        f"Result {kind}. Reason {item['reason']}.",
        action,
        *sample,
    ]
    if mode == "observe" and kind not in ("verified", "failed"):
        lines.insert(1, "Observe mode. No changes were made.")
    enqueue(
        db,
        f"RP-{ident}-{kind}",
        kind,
        f"{title} • {CHANNELS[item['channel']]} • RP-{ident:04d}",
        "\n".join(lines),
        now,
        ident,
    )


def deliver(db, cfg, revision, refreshing=False):
    now = config.now()
    with admitted(db, revision):
        # Only one session holds the dispatcher lock. A lost session releases its claim.
        row = one(
            db,
            """select o.*,i.state from recovery.outbox o left join recovery.incident i
                         on i.id=o.incident where sent is null and suppressed is null and not exhausted
                         and due<=%s and (not %s or o.kind in ('verified','failed'))
                         order by created,token limit 1""",
            now,
            refreshing,
        )
        if not row:
            return
        current = guard(db, revision)
        if row["incident"] and (
            row["state"] != row["kind"] or (row["kind"] == "proposal" and current["mode"] != "observe")
        ):
            db.execute(
                "update recovery.outbox set suppressed='superseded' where token=%s", (row["token"],)
            )
            return
        installation = scalar(db, "select installation_id from recovery.installation")
        token = digest([str(installation), row["token"]])
        try:
            route, _ = transmit(cfg, row["subject"], row["body"], token, lambda: guard(db, revision))
        except (OSError, smtplib.SMTPException, Refused) as error:
            if isinstance(error, Refused):
                guard(db, revision)  # A pause must not consume a delivery attempt.
            delay = min(3600, 30 * 2 ** min(row["attempts"], 7)) + random.randrange(15)
            with db.transaction():
                db.execute(
                    """update recovery.outbox set attempts=attempts+1,due=%s,
                              exhausted=attempts>=7 where token=%s""",
                    (now + timedelta(seconds=delay), row["token"]),
                )
                db.execute(
                    "insert into recovery.failures values(%s,%s,%s)",
                    (now, row["token"], type(error).__name__),
                )
            return
        with db.transaction():
            db.execute("update recovery.outbox set sent=%s where token=%s", (now, row["token"]))
            if row["kind"] == "weekly":
                db.execute("update recovery.runtime set last_weekly=%s", (now,))
        return route


def calendar(cfg, now):
    local = now.astimezone(cfg.zone)
    monday = local.date() - timedelta(days=local.weekday())
    due = local.combine(monday + timedelta(days=cfg.day), cfg.clock, cfg.zone)
    if due.astimezone(timezone.utc) > now:
        monday -= timedelta(weeks=1)
        due -= timedelta(weeks=1)
    end = local.combine(monday, local.min.time(), cfg.zone)
    return end - timedelta(weeks=1), end, due + timedelta(weeks=1)


def schedule_counts(changes, start, end):
    expected, paused = 0, 0
    for i, row in enumerate(changes):
        left = max(row["changed"], start)
        right = min(changes[i + 1]["changed"], end) if i + 1 < len(changes) else end
        seconds = max(0, int((right - left).total_seconds()))
        if row["mode"] == "paused":
            paused += seconds
        else:
            expected += (seconds + row["cadence"] - 1) // row["cadence"]
    return expected, paused


def weekly(db, cfg, mode, now):
    local_start, local_end, due = calendar(cfg, now)
    start, end = (v.astimezone(timezone.utc) for v in (local_start, local_end))
    week = local_start.date()
    with db.transaction():
        db.execute("update recovery.runtime set next_weekly=%s", (due,))
        installed = scalar(db, "select min(changed) from recovery.transitions")
        if installed >= end or not one(
            db,
            """insert into recovery.weeks values(%s,'queued')
                                         on conflict do nothing returning week""",
            week,
        ):
            return
        first_day = installed.astimezone(cfg.zone).date()
        first_day -= timedelta(days=first_day.weekday())
        db.execute(
            """insert into recovery.weeks select d::date,'missed' from
                      generate_series(%s::date,%s::date,interval '7 days') d on conflict do nothing""",
            (first_day, week - timedelta(days=7)),
        )
        db.execute("""update recovery.outbox set suppressed='newer_week' where kind='weekly'
                      and sent is null and suppressed is null""")
        changes = db.execute(
            """select * from recovery.transitions where changed<%s
                                order by changed,revision""",
            (end,),
        ).fetchall()
        expected, paused = schedule_counts(changes, start, end)
        runs = one(
            db,
            """select count(*) filter(where state='complete') as completed,
                    count(*) filter(where state<>'complete') as failed,
                    max(finished) filter(where state='complete') as last,
                    count(*) filter(where channels->>'0'='verified') as main,
                    count(*) filter(where channels->>'1'='verified') as mellow,
                    count(*) filter(where channels->>'2'='verified') as rock
                    from recovery.runs where kind='scheduled' and started>=%s and started<%s""",
            start,
            end,
        )
        missing = scalar(
            db,
            """select count(*) from (select source_key,min(confirmed_at) as first_at
                            from recovery.candidate where confirmed_at is not null group by source_key) c
                            where first_at>=%s and first_at<%s""",
            start,
            end,
        )
        repaired = scalar(
            db,
            """select coalesce(sum(restored),0) from recovery.incident
                             where checked>=%s and checked<%s and state='verified'""",
            start,
            end,
        )
        open_count = scalar(
            db,
            """select count(*) from recovery.incident where detected<%s
                               and (resolved is null or resolved>=%s)""",
            end,
            end,
        )
        failed = scalar(
            db, "select count(*) from recovery.failures where occurred>=%s and occurred<%s", start, end
        )
        missed = max(0, expected - runs["completed"] - runs["failed"])
        partial = installed > start
        bad = partial or missed or runs["failed"] or open_count or failed or not runs["last"]
        status = "Degraded" if bad else "Healthy"
        span = f"{week} – {(local_end - timedelta(days=1)).date()}"
        body = (
            f"{span} {cfg.zone} [{start}, {end}) UTC\n{mode} • {cfg.build} • {status}\n"
            f"Partial week {partial}. Intentional pause {paused}s. Last success {stamp(runs['last'], cfg)}.\n"
            f"Scheduled {expected}, completed {runs['completed']}, failed {runs['failed']}, "
            f"missed {missed} (possible downtime).\n"
            f"Verified scans Main {runs['main']}, Mellow {runs['mellow']}, RockIt! {runs['rock']}.\n"
            f"Confirmed missing {missing}. Verified plays {repaired}. Open at end {open_count}. "
            f"Mail failures {failed}.\n"
            + ("Check status, unknown coverage and delivery backlog." if bad else "No action needed.")
        )
        enqueue(db, "weekly-" + str(week), "weekly", f"Weekly health • {span} • {status}", body, now)
