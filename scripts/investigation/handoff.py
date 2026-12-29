"""One bounded, atomically replaced projection. No credentials or model text."""

import fcntl
import json
import os
from pathlib import Path

from .evidence import DAY


def project(report):
    case = report["case"]
    return dict(
        id=case["id"],
        members=case["members"],
        channels=case["channels"],
        version=case.get("incident_version", case["version"]),
        revision=report["revision"],
        state=case["state"],
        reason=case["reason"],
        start=case["start"],
        end=case["end"],
        at=report["at"],
        cause=report["cause"],
        status=report["status"],
        ai=report["planner"] == "gemini" and report["status"] == "completed",
        calls=report["usage"]["requests"],
        ms=report["elapsed_ms"],
        facts={r["tool"]: r["counts"] for r in report["evidence"] if r["status"] == "observed"},
    )


def snapshot(store, revision, interval):
    now = store.now()
    cutoff = now - 16 * DAY
    records = []
    for row in store.sql(
        """SELECT report FROM jobs WHERE site=? AND closed>=?
        AND json_extract(report,'$.synthetic')=0 AND json_extract(report,'$.status')<>'superseded'
        AND json_extract(report,'$.planner')<>'scripted'
        ORDER BY closed DESC,rowid DESC LIMIT 257""",
        cutoff,
    ):
        records.append(project(json.loads(row["report"])))
    usage = [
        list(row)
        for row in store.sql(
            """SELECT at,tokens,nano_usd FROM attempts
        WHERE site=? AND at>=? AND synthetic=0 ORDER BY at DESC LIMIT 513""",
            cutoff,
        )
    ]
    reviews = [
        [r["at"], json.loads(r["reviews"])]
        for r in store.sql(
            "SELECT * FROM polls WHERE site=? AND at>=? ORDER BY at DESC LIMIT 129", cutoff
        )
    ]
    partial = len(records) > 256 or len(usage) > 512 or len(reviews) > 128
    return dict(
        schema=1,
        site=store.site,
        revision=revision,
        at=now,
        interval=interval,
        since=now if partial else store.get("coverage_since", now),
        cases=records[:256],
        usage=usage[:512],
        reviews=reviews[:128],
    )


def publish(store, revision, interval, folder, check):
    # One projector at a time, including when two processes share the local volume.
    with open(Path(folder) / ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        write_snapshot(store, revision, interval, folder, check)


def write_snapshot(store, revision, interval, folder, check):
    feed = snapshot(store, revision, interval)
    data = json.dumps(feed, separators=(",", ":")).encode()
    if len(data) > 512 * 1024:
        raise ValueError("feed size")
    # A single publisher owns the folder. Reuse a fixed temporary name after a crash.
    tmp = Path(folder) / ".pending"
    fd = os.open(tmp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    check()
    tmp.replace(Path(folder) / "feed.json")
    store.set("last_handoff", feed["at"])
