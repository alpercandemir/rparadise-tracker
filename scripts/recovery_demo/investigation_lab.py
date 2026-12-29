"""Mounted only into a disposable, internal-network investigator."""

import json
import os
import sys
import threading
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import psycopg
from investigation import evidence
from investigation.__main__ import PATH, poll
from investigation.agent import render
from investigation.evidence import Database, connect
from investigation.fixtures import EXPECTED, replay
from investigation.store import Ledger
from sdk_checks import FAKE, STEPS, Capture


def grants(pg):
    assert os.geteuid() == 65534 and not os.access("/worker", os.W_OK)
    assert not os.getenv("GEMINI_MODEL")
    assert not any(k.startswith("RECOVERY_") or k.startswith("GEMINI_API_KEY") for k in os.environ)
    assert set(os.listdir("/run/secrets")) == {"investigation_password"}
    assert all(
        Path(folder).is_dir() and os.access(folder, os.W_OK) for folder in ("/handoff", "/private")
    )
    assert not Path("/var/run/docker.sock").exists()
    assert not any(
        line.split()[1] == "00000000" for line in Path("/proc/net/route").read_text().splitlines()[1:]
    )
    # Prove privileges, independently of the client-side read-only default.
    pg.execute("SET default_transaction_read_only=off")
    for query in (
        "UPDATE public.song SET play_count=1",
        "DELETE FROM public.playback_event",
        "UPDATE recovery.incident SET state='review'",
        "SELECT evidence FROM recovery.candidate",
        "SELECT cache FROM recovery.coverage",
        "SELECT body FROM recovery.outbox",
        "DELETE FROM recovery.outbox",
        "SELECT recovery.prune()",
        "SELECT recovery.rejected_identity('x')",
        "SET ROLE recovery_worker",
        "INSERT INTO investigation.incidents(channel) VALUES('0')",
        "SELECT * FROM recovery.control",
    ):
        try:
            pg.execute(query)
        except psycopg.errors.InsufficientPrivilege:
            continue
        raise AssertionError(query)
    pg.execute("SET default_transaction_read_only=on")
    for view in ("control", "incidents", "coverage", "scans", "decisions", "writes"):
        pg.execute("SELECT * FROM investigation." + view + " LIMIT 1")
    print("Reader privileges verified. Internal network, no mail secrets, writable private volumes.")


class Telemetry(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlsplit(self.path)
        args = parse_qs(parsed.query)
        query = args["query"][0]
        if parsed.path == "/api/v1/query":
            assert query == evidence.QUERY
            end = int(args["time"][0])
            rows = []

            def add(key, val, **labels):
                rows.append(dict(metric=dict(signal=key, job="app", **labels), value=[end, str(val)]))

            add("scrape", int(self.server.case != "scrape"))
            add("samples", 10)
            add("uptime", 800)
            add("pending", 3)
            for channel in "012":
                add("age", 5 if self.server.case == "history" else 210, channel=channel)
                add("sample_age", 10, channel=channel)
                add(
                    "poll",
                    0 if self.server.case == "history" else 3,
                    channel=channel,
                    outcome="failure",
                )
                add(
                    "poll",
                    3 if self.server.case == "history" else 0,
                    channel=channel,
                    outcome="success",
                )
            data = dict(resultType="vector", result=rows)
        else:
            assert parsed.path == "/loki/api/v1/query_range" and '{service="app"}' in query
            end = int(args["end"][0]) // 10**9
            data = dict(
                resultType="matrix", result=[dict(metric={}, values=[[end - 60, "2"], [end, "1"]])]
            )
        response = json.dumps(dict(status="success", data=data)).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def log_message(self, *args):
        pass


def exercise(db, action, now):
    server = HTTPServer(("127.0.0.1", 0), Telemetry)
    server.case = action
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def local(host, port, timeout):
        assert (host, port) in (("prometheus", 9090), ("loki", 3100))
        return HTTPConnection(*server.server_address, timeout=timeout)

    store = Ledger(PATH, db.control()["installation"], lambda: now)
    try:
        if action == "peers":
            current = db.recent(now)
            assert len(current) == 3
            for case in current:
                assert db.read("compare_channels", case)["healthy_peers"] == 0
            print("A verified scan with three simultaneous disputes has zero healthy peers.")
            return
        if action == "weekly":
            weekly(store, db, now)
            return
        if action == "demo":
            for name, expected in EXPECTED.items():
                report = replay(name)
                if report:
                    print(render(report))
                    assert report["cause"] == expected
                else:
                    print(name, "skipped")
            case = db.recent(now)[0]
            for tool in (
                "inspect_history",
                "compare_channels",
                "inspect_verification",
                "find_similar_incidents",
            ):
                print(tool, db.read(tool, case))
        steps = {
            "identity": ["inspect_history", "compare_channels", "localized_conflict"],
            "history": ["inspect_collector", "inspect_history", "history_impaired"],
            "scrape": ["inspect_collector", "insufficient_evidence"],
            "waiting": [],
            "repeat": [],
        }.get(action, STEPS)
        capture = Capture(steps)
        with patch.dict(os.environ, FAKE, clear=True), patch.object(evidence, "HTTPConnection", local):
            results = poll(store, db, 60, capture.factory, active=lambda: True)
        print("Synthetic transport only.", store.status())
        if action == "waiting":
            assert len(results) == 1 and results[0]["status"] == "no_evidence" and not capture.requests
        elif action == "repeat":
            assert not results and not capture.requests
        else:
            assert len(results) == 1, results
            print(render(results[0]))
            expected = {"demo": "pool_pressure", "critical": "committed_mismatch"}.get(
                action, EXPECTED.get(action)
            )
            assert results[0]["cause"] == expected, results[0]
            assert len(capture.requests) == (0 if action == "critical" else len(steps))
    finally:
        server.shutdown()
        server.server_close()
        store.db.close()


def weekly(store, db, now):
    # Reuse the pressure -> history correction, with its original six attempts.
    # Add one actual abstention and one provider error through the SDK transport.
    from investigation.agent import run_case
    from investigation.fixtures import NOW, Fixture, replay_read
    from investigation.handoff import publish

    revision = db.control()["revision"]
    for ident, name, channel, step, status in (
        (4301, "identity", "1", "insufficient_evidence", "completed"),
        (4401, "pressure", "2", 400, "failed"),
    ):
        fixture = Fixture(name, ident)
        fixture.row["channel"] = channel
        store.clock = lambda ident=ident: NOW + ident
        capture = Capture([step])
        with patch.dict(os.environ, FAKE, clear=True):
            report = run_case(
                store,
                fixture,
                fixture.recent(NOW)[0],
                fixture.control(),
                capture.factory,
                read=replay_read,
            )
        assert report["status"] == status and len(capture.requests) == 1
    # Inject the quiet poll coverage and the older outstanding review at period end.
    store.clock = lambda: now - 86400
    store.pulse([4301], 60)
    store.clock = lambda: now
    store.pulse([], 60)
    store.set("coverage_since", now - 9 * 86400)
    publish(store, revision, 60, Path("/handoff"), lambda: None)
    assert store.sql("SELECT count(*) FROM attempts WHERE site=?").fetchone()[0] == 8


with connect() as pg:
    if sys.argv[1] == "corrupt":
        Path("/handoff/feed.json").write_text("invalid feed")
    elif sys.argv[1] == "grants":
        grants(pg)
    else:
        exercise(Database(pg), sys.argv[1], int(sys.argv[2]))
