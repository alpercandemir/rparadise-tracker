"""Private foreground worker. Only the explicit synthetic evaluation subcommand can bypass live opt-in."""

import argparse
import json
import os
import secrets
import signal
import sys
import threading
from pathlib import Path

from .agent import render, run_case
from .evidence import DAY, Database, Fenced, connect
from .fixtures import evaluate, replay
from .gemini import Gemini
from .handoff import publish
from .store import Ledger, inspect

ROOT = Path("/private")
PATH = ROOT / "investigations.db"
FEED = Path("/handoff")
STOP = threading.Event()


def generation(folder):
    try:
        return (folder / "generation").read_text()
    except FileNotFoundError:
        return ""


def paused():
    try:
        (FEED / "paused").lstat()
    except FileNotFoundError:
        return False
    except OSError:
        pass
    return True


def enabled():
    return os.getenv("INVESTIGATION_ENABLED", "false").lower() == "true" and not STOP.is_set()


def live():
    return os.getenv("INVESTIGATION_GEMINI_ENABLED", "false").lower() == "true"


def setting(key, default, low=1):
    value = int(os.getenv("INVESTIGATION_" + key, default))
    if not low <= value <= (900 if key == "POLL_SECONDS" else default):
        raise ValueError("configuration")
    return value


def poll(store, db, interval, factory, folder=FEED, active=enabled, **options):
    control = db.control()
    store.set("mode", control["mode"])
    if not active() or control["mode"] == "paused":
        store.set("decision", "paused")
        return

    initial = generation(folder)

    def running():
        return active() and generation(folder) == initial

    def check():
        if not running() or control != db.control():
            raise Fenced

    reports = []
    if store.get("since") is None:
        store.set("since", store.now() - DAY)
    batch = db.recent(store.now(), store.get("since"), store.get("cursor"))
    store.pulse(db.reviews(), interval)
    next_page = getattr(db, "next_page", None)
    if next_page:
        store.set("coverage_since", store.now())
    store.set("error", None)
    for case in batch:
        check()
        case["generation"] = initial
        report = run_case(store, db, case, control, factory, active=running, **options)
        if report:
            reports.append(report)
            publish(store, control["revision"], interval, folder, check)
        if len(reports) >= 3:
            break
    store.set("cursor", next_page)
    if not reports:
        store.set("decision", "unchanged_or_claimed" if batch else "no_actionable_incident")
        publish(store, control["revision"], interval, folder, check)
    return reports


def worker(action):
    interval = setting("POLL_SECONDS", 60, 10)
    if not enabled():
        print("Investigation disabled.", flush=True)
        if action == "run":
            STOP.wait()
        return
    while enabled():
        if paused():
            if action != "run":
                raise Fenced
            STOP.wait(interval)
            continue
        store = None
        try:
            with connect() as pg:
                db = Database(pg)
                control = db.control()
                store = Ledger(
                    PATH,
                    control["installation"],
                    per_case=setting("MAX_REQUESTS_PER_INCIDENT", 6),
                    daily=setting("MAX_REQUESTS_PER_DAY", 30),
                )
                store.set("daily", store.daily)
                store.db.execute(
                    "INSERT OR REPLACE INTO settings VALUES('', 'current', ?)",
                    (json.dumps(store.site),),
                )
                if action == "clear-denial":
                    store.set("suspended", False)
                    return
                if action == "eval-paid":
                    if control["mode"] == "paused":
                        raise Fenced
                    epoch = generation(FEED)
                    evaluate(
                        Gemini,
                        store,
                        lambda db=db, control=control, epoch=epoch: (
                            enabled()
                            and not paused()
                            and generation(FEED) == epoch
                            and db.control() == control
                        ),
                    )
                    return
                poll(
                    store,
                    db,
                    interval,
                    Gemini if live() else None,
                    active=lambda: enabled() and not paused(),
                )
                print(json.dumps(store.status()), flush=True)
        except Exception as error:
            if action != "run":
                raise
            # Never forward SDK, filesystem or connection messages.
            reason = (
                "control changed"
                if isinstance(error, Fenced)
                else "check configuration, grants and storage"
            )
            print(json.dumps(dict(error=reason)), flush=True)
            if store:
                store.set("error", reason)
        finally:
            if store:
                store.db.close()
        STOP.wait(interval)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "run",
            "eval",
            "eval-paid",
            "status",
            "report",
            "replay",
            "clear-denial",
            "pause",
            "resume",
        ],
    )
    parser.add_argument("--incident", type=int)
    parser.add_argument("--case")
    parser.add_argument("--allow-paid-synthetic", action="store_true")
    args = parser.parse_args()
    if args.action == "pause":
        (FEED / "paused").touch(exist_ok=True)
        (FEED / "generation").write_text(secrets.token_hex(16))
        print("Advisory requests and handoff paused.")
    elif args.action == "resume":
        (FEED / "feed.json").unlink(missing_ok=True)
        (FEED / "paused").unlink(missing_ok=True)
        print("Advisory polling can resume.")
    elif args.action == "eval":
        evaluate()
    elif args.action == "replay":
        result = replay(args.case)
        if result:
            print(render(result), json.dumps(result, indent=2), sep="\n")
        else:
            print("Synthetic case skipped.")
    elif args.action in ("status", "report"):
        if args.action == "report" and not args.incident:
            parser.error("Provide a positive incident ID")
        if args.action == "status":
            print(json.dumps(dict(enabled=enabled(), paused=paused(), live=live())))
        results = list(inspect(PATH, args.incident))
        if not results:
            sys.exit("No matching investigation.")
        for result in results:
            if args.incident:
                print(render(result))
            print(json.dumps(result, indent=2))
    else:
        if args.action == "eval-paid" and not args.allow_paid_synthetic:
            parser.error("Paid synthetic evaluation requires --allow-paid-synthetic")
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: STOP.set())
        worker(args.action)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("Investigation unavailable. Check command, configuration, permissions and storage.")
