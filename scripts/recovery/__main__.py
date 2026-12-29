"""Foreground worker and local Compose exec commands."""

import argparse
import json
import os
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import psycopg

from . import config, mail
from .config import Refused
from .db import (
    DISPATCH,
    LEADER,
    acquire,
    admitted,
    connect,
    one,
    pulse,
    scalar,
    schema,
    state,
    transition,
)
from .scan import scan


def log(**fields):
    print(json.dumps(fields, default=str, ensure_ascii=True), flush=True)


def diagnostic(error):
    if isinstance(error, Refused):
        return str(error)
    if isinstance(error, psycopg.Error):
        return f"Check PostgreSQL availability, recovery migration and grants ({error.sqlstate})"
    return type(error).__name__


def status(db, cfg, incident=None):
    current = state(db)
    runtime = one(
        db,
        """select *,heartbeat>clock_timestamp()-interval '75 seconds'
                      as fresh from recovery.runtime""",
    )
    paused = current["mode"] == "paused"
    now = config.now()
    overdue = (
        not paused
        and runtime["next_scan"]
        and (now - runtime["next_scan"]).total_seconds() > cfg.interval
    )
    result = {
        **current,
        **runtime,
        "pause_seconds": int((now - current["changed"]).total_seconds()) if paused else 0,
        "healthy": bool(runtime["fresh"] and not overdue),
        "email_provider": cfg.provider,
        "last_scan": one(db, "select * from recovery.runs order by started desc limit 1"),
        "coverage": db.execute("""select channel,required_from,verified_to,last_success,error
                                    from recovery.coverage order by channel""").fetchall(),
        "open": db.execute("""select id,channel,state,reason,confirmed from recovery.incident
                                where resolved is null order by detected limit 20""").fetchall(),
        **one(
            db,
            """select count(*) filter(where resolved is null) as unresolved,
                        count(*) filter(where state in ('unverified','failed')) as pending_verification,
                        coalesce(sum(restored),0) as repaired,count(*) filter(where state='review') as blocked
                        from recovery.incident""",
        ),
        **one(
            db,
            """select count(*) as backlog,min(created) as oldest_pending,
                        count(*) filter(where exhausted) as exhausted from recovery.outbox
                        where sent is null and suppressed is null and kind not like 'investigation-%%'""",
        ),
        "failures": scalar(
            db, "select count(*) from recovery.failures where token not like 'investigation-%%'"
        ),
        "last_mail_failure": one(
            db,
            "select occurred, reason from recovery.failures where token not like 'investigation-%%' order by occurred desc limit 1",
        ),
        "investigation_mail": one(
            db,
            """select
            count(*) filter(where sent is not null) as accepted,
            count(*) filter(where sent is null and suppressed is null and not exhausted) as pending,
            count(*) filter(where suppressed is not null) as suppressed,
            count(*) filter(where exhausted) as exhausted,
            coalesce(sum(attempts),0) as failed_attempts
            from recovery.outbox where kind like 'investigation-%%'""",
        ),
    }
    if incident:
        result["incident"] = one(db, "select * from recovery.incident where id=%s", incident)
        if not result["incident"]:
            raise Refused("Unknown incident")
        result["mail"] = db.execute(
            """select kind,subject,body,sent,attempts,suppressed,exhausted from recovery.outbox
                                     where incident=%s""",
            (incident,),
        ).fetchall()
        result["decisions"] = db.execute(
            """select source_key,at_time,decision from recovery.candidate
                                       where incident=%s order by at_time""",
            (incident,),
        ).fetchall()
    return result


class Metrics(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/metrics":
            self.send_error(404)
            return
        try:
            with connect() as db:
                data = status(db, self.server.cfg)
            values = {
                k: data[k]
                for k in (
                    "backlog",
                    "pause_seconds",
                    "blocked",
                    "repaired",
                    "failures",
                    "pending_verification",
                    "unresolved",
                    "exhausted",
                )
            }
            values["paused"] = int(data["mode"] == "paused")
            for k in ("heartbeat", "oldest_pending", "last_success", "next_scan"):
                values[k + "_seconds"] = data[k].timestamp() if data[k] else 0
            for row in data["coverage"]:
                label = '{channel="' + row["channel"] + '"}'
                values["coverage_seconds" + label] = (
                    row["verified_to"].timestamp() if row["verified_to"] else 0
                )
            content = "".join(f"rp_recovery_{key} {value}\n" for key, value in values.items())
        except Exception:
            self.send_error(503)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.end_headers()
        self.wfile.write(content.encode())


def dispatcher(cfg, stop, ready):
    while not stop.wait(1):
        if not ready:
            continue
        try:
            with connect() as db:
                if acquire(db, DISPATCH):
                    while ready and not stop.is_set():
                        revision = ready.get("revision")
                        if revision:
                            route = mail.deliver(db, cfg, revision, ready.get("refreshing", True))
                            if route:
                                log(dispatch="accepted", provider=route)
                        stop.wait(2)
        except Exception as error:
            log(dispatch=diagnostic(error))
        stop.wait(5)


def lead(db, cfg, stop, ready):
    schema(db)
    current = transition(db, cfg, "init", mail.probe)
    db.execute(
        "update recovery.runs set state='interrupted',finished=%s where state='running'", (config.now(),)
    )
    db.execute("update recovery.runtime set running=null")
    previous = None
    last_weekly_check = None
    while not stop.is_set():
        current = state(db)
        revision = current["revision"]
        active = current["mode"] != "paused"
        if previous != revision:
            ready.clear()
            if active:
                cfg.credentials()
            if current["mode"] == "auto":
                schema(db, True)
            log(mode=current["mode"], revision=revision, build=cfg.build)
        pulse(db, cfg)
        if active:
            due = scalar(
                db,
                """select requested is not null or next_scan is null or next_scan<=%s
                            from recovery.runtime""",
                config.now(),
            )
            with admitted(db, revision):
                if previous != revision or due:
                    log(**scan(db, cfg, current, stop, ready, previous is None))
                instant = config.now()
                minute = instant.replace(second=0, microsecond=0)
                if minute != last_weekly_check or previous != revision:
                    mail.weekly(db, cfg, current["mode"], instant)
                    last_weekly_check = minute
                ready["refreshing"] = False
        previous = revision
        stop.wait(2)


def run(cfg):
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    server = HTTPServer(("0.0.0.0", 9109), Metrics)
    server.cfg = cfg
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ready = {}
    sender = threading.Thread(target=dispatcher, args=(cfg, stop, ready))
    sender.start()
    try:
        while not stop.is_set():
            try:
                with connect() as db:
                    if acquire(db, LEADER):
                        lead(db, cfg, stop, ready)
            except Exception as error:
                log(worker=diagnostic(error))
            ready.clear()
            stop.wait(5)
    finally:
        stop.set()
        sender.join(20)
        server.shutdown()


def command(db, cfg, action, ident):
    schema(db)
    if action in ("auto", "observe", "pause", "resume"):
        result = transition(db, cfg, action, mail.probe)
        log(**result, drained=True)
        return
    if action == "preflight":
        row = one(db, "select mode,revision from recovery.control")
        mode = row["mode"] or cfg.initial
        if mode not in ("observe", "paused", "auto"):
            raise Refused("Invalid mode")
        if mode != "paused":
            cfg.credentials()
        if mode == "auto":
            schema(db, True)
            mail.probe(cfg)
        print(mode, row["revision"])
        return
    data = status(db, cfg, ident)
    if action == "status":
        log(**data)
    if action == "retry-mail" and data["mode"] == "paused":
        raise Refused("Paused. Resume before releasing mail")
    if not data["healthy"]:
        raise Refused("Stale worker heartbeat or overdue scan")
    if action in ("health", "identity"):
        if data["instance"] != os.uname().nodename or data["build"] != cfg.build:
            raise Refused("Waiting for heartbeat from this revision")
        if data["mode"] == "auto":
            schema(db, True)
            cfg.credentials()
        if action == "identity":
            print(data["mode"], data["revision"], data["build"])
    if action == "scan":
        with db.transaction():
            if state(db, True)["mode"] == "paused":
                raise Refused("Paused. Resume before requesting a scan")
            token = scalar(
                db,
                """update recovery.runtime set requested=case when running is null
                           then coalesce(requested,gen_random_uuid()) end returning coalesce(running,requested)""",
            )
        log(run=token)
    if action == "retry-mail":
        log(
            retried=db.execute(
                """update recovery.outbox set exhausted=false,attempts=0,due=%s
                               where exhausted and sent is null and suppressed is null""",
                (config.now(),),
            ).rowcount
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=(
            "run",
            "health",
            "preflight",
            "identity",
            "status",
            "pause",
            "resume",
            "auto",
            "observe",
            "scan",
            "retry-mail",
        ),
    )
    parser.add_argument("--incident", type=int)
    args = parser.parse_args()
    try:
        cfg = config.Settings()
        if args.action == "run":
            run(cfg)
        else:
            with connect() as db:
                command(db, cfg, args.action, args.incident)
    except Exception as error:
        log(error=diagnostic(error))
        sys.exit(1)


if __name__ == "__main__":
    main()
