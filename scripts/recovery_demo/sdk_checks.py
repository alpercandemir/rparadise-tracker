"""Run inside the isolated investigation image with the actual pinned SDK."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from investigation.agent import run_case
from investigation.fixtures import Fixture, replay_read
from investigation.gemini import Gemini, credentials
from investigation.store import Ledger


class Capture:
    def __init__(self, steps):
        self.steps = list(steps)
        self.requests = []

    def factory(self, reserve, usage):
        return Gemini(reserve, usage, httpx.MockTransport(self.send))

    def send(self, request):
        payload = json.loads(request.content)
        self.requests.append(payload)
        assert request.headers["x-goog-api-key"] == "FAKE_KEY"
        assert "FAKE_KEY" not in str(request.url) + str(payload)
        assert "PRIVATE_SENTINEL" not in str(payload)
        assert "1796905380" not in str(payload)
        assert "installation" not in str(payload)
        assert "incident_id" not in str(payload)
        assert payload["toolConfig"]["functionCallingConfig"]["mode"] == "ANY"
        assert payload["generationConfig"]["maxOutputTokens"] == 1024
        step = self.steps.pop(0)
        if callable(step):
            step = step()
        if step == "blocked":
            return httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})
        if step == "timeout":
            raise httpx.ReadTimeout("PRIVATE_SENTINEL")
        if isinstance(step, int):
            return httpx.Response(
                step,
                headers={"Retry-After": "2"},
                json=dict(error=dict(code=step, message="PRIVATE_SENTINEL")),
            )
        replies = [
            part["functionResponse"]
            for c in payload["contents"]
            for part in c["parts"]
            if "functionResponse" in part
        ]
        if replies:
            assert replies[-1]["id"] == "turn" + str(len(replies))
            assert payload["contents"][-2]["parts"][0]["thoughtSignature"] == "c2ln"
        if isinstance(step, str):
            if step in (
                "pool_pressure",
                "history_impaired",
                "insufficient_evidence",
                "localized_conflict",
            ):
                args = dict(
                    cause=step,
                    citations=[r["response"]["id"] for r in replies if r["response"]["counts"]],
                )
                step = ("submit_assessment", args)
            else:
                step = (step, {})
        if isinstance(step, tuple):
            name, args = step
            part = dict(
                functionCall=dict(name=name, args=args, id="turn" + str(len(replies) + 1)),
                thoughtSignature="c2ln",
            )
            step = [part]
        return httpx.Response(
            200,
            json=dict(
                candidates=[dict(content=dict(role="model", parts=step), finishReason="STOP")],
                usageMetadata=dict(totalTokenCount=15),
            ),
        )


FAKE = dict(
    GEMINI_MODEL="gemini-3.6-flash",
    GEMINI_API_KEY="FAKE_KEY",
    GOOGLE_API_KEY="PRIVATE_SENTINEL",
    GOOGLE_GENAI_USE_VERTEXAI="true",
)
STEPS = ("inspect_collector", "inspect_logs", "pool_pressure")


@patch.dict(os.environ, FAKE, clear=True)
class Transport(unittest.TestCase):
    def setUp(self):
        self.fixture = Fixture()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "store"
        self.open()

    def open(self):
        self.db = Ledger(self.path, "fixture", lambda: self.fixture.now)
        self.addCleanup(self.db.db.close)

    def go(self, steps, sleep=lambda _: None):
        f = self.fixture
        script = Capture(steps)
        r = run_case(
            self.db, f, f.recent(f.now)[0], f.control(), script.factory, read=replay_read, sleep=sleep
        )
        self.assertNotIn("PRIVATE_SENTINEL", json.dumps(r))
        self.assertNotIn("thoughtSignature", json.dumps(r))
        return r, script

    def test_three_turns_and_restart(self):
        result, capture = self.go(STEPS)
        self.assertEqual(len(capture.requests), 3, result)
        self.assertEqual(result["cause"], "pool_pressure", result)
        self.assertEqual(len(result["evidence"]), 2)
        self.assertEqual(result["usage"], dict(requests=3, tokens=45, known=3, estimated_nano_usd=None))
        self.open()
        self.fixture.now += 45000
        self.assertIsNone(self.go([])[0])
        self.fixture.row["confirmed"] = 1
        self.assertEqual(self.go(STEPS)[0]["usage"]["requests"], 3)
        self.fixture.row["confirmed"] = 2
        self.assertIsNone(self.go([])[0])

    def test_no_requests_for_non_actionable_or_resolved_cases(self):
        self.fixture = Fixture("limit")
        result, capture = self.go([])
        self.assertEqual(result["status"], "baseline")
        self.assertEqual(len(capture.requests), 0)
        self.fixture = Fixture("missing", 43)
        result, capture = self.go([])
        self.assertEqual(result["status"], "no_evidence")
        self.assertEqual(len(capture.requests), 0)
        for i, reason in enumerate(("changed_source", "archive_disagrees", "provider_unavailable")):
            self.fixture = Fixture("identity", 50 + i)
            self.fixture.row.update(state="degraded", reason=reason, escalated=i == 2)
            result, capture = self.go(["insufficient_evidence"])
            self.assertEqual((result["status"], len(capture.requests)), ("completed", 1))

    def test_429_timeout_and_lifetime_ceiling(self):
        waits = []
        result, capture = self.go([429, "timeout", *STEPS], waits.append)
        self.assertEqual((5, [2, 2]), (len(capture.requests), waits), result)
        self.fixture.row["confirmed"] = 1
        result, capture = self.go(STEPS)
        self.assertEqual(1, len(capture.requests))
        self.assertEqual(result["status"], "limited")
        self.assertEqual(self.db.today(), 6)

    def test_daily_ceiling_and_isolation(self):
        for i in range(11):
            self.fixture.row["id"] = i + 10
            result, capture = self.go(STEPS)
            self.assertEqual(3 if i < 10 else 0, len(capture.requests), result)
            if capture.requests:
                self.assertEqual(len(capture.requests[0]["contents"]), 1)
            self.open()
        self.assertEqual(self.db.today(), 30)
        self.assertEqual(result["status"], "limited")

    def test_denial_suspends_and_missing_key_stays_offline(self):
        for code in (401, 403):
            self.db.set("suspended", False)
            self.fixture.row["id"] = code
            result, capture = self.go([code])
            self.assertEqual(result["status"], "denied", result)
            self.assertEqual(len(capture.requests), 1)
            self.open()
            self.fixture.row["id"] += 1
            self.assertFalse(self.go([])[1].requests)
        del os.environ["GEMINI_API_KEY"]
        with self.assertRaises(ValueError):
            credentials()
        path = Path(self.temp.name) / "key"
        os.environ["GEMINI_API_KEY_FILE"] = str(path)
        with self.assertRaises(ValueError):
            credentials()
        path.write_text("FAKE_KEY\n")
        self.assertEqual(credentials()[0], "FAKE_KEY")
        os.environ["GEMINI_API_KEY"] = "also-configured"
        with self.assertRaises(ValueError):
            credentials()

    def test_empty_file_setting_cannot_fall_back_to_environment(self):
        os.environ["GEMINI_API_KEY_FILE"] = ""
        report, capture = self.go([])
        self.assertEqual("configuration_error", report["status"])
        self.assertFalse(capture.requests)
        self.assertEqual(0, self.db.today())

    def test_after_midnight_same_case_and_explained_degradation_never_call(self):
        self.go(STEPS)
        self.fixture.now += 12 * 3600
        self.open()
        self.assertEqual(0, self.db.today())
        self.assertIsNone(self.go([])[0])
        for i, reason in enumerate(
            ("pending_verification", "coverage_limit", "row_limit", "observation_limit")
        ):
            self.fixture.row.update(id=i + 60, state="degraded", reason=reason)
            result, capture = self.go([])
            self.assertEqual("baseline", result["status"])
            self.assertFalse(capture.requests)

    def test_malformed_refused_unknown_and_cross_case(self):
        part = dict(functionCall=dict(name="inspect_logs", args={}))
        cases = [
            [],
            "blocked",
            [part, part],
            [dict(text="PRIVATE_SENTINEL")],
            "other",
            ("inspect_logs", {"path": "PRIVATE_SENTINEL"}),
            ("submit_assessment", dict(cause="pool_pressure", citations=["invented"])),
            ("submit_assessment", dict(cause="unsafe", citations=[])),
        ]
        for i, step in enumerate(cases):
            self.fixture.row["id"] = 100 + i
            result, capture = self.go([step])
            self.assertEqual(1, len(capture.requests))
            self.assertEqual(result["status"], "failed")
            self.assertFalse(result["evidence"])

    def test_late_pause_and_resolution(self):
        for i, change in enumerate(
            (
                lambda: setattr(self.fixture, "mode", "paused"),
                lambda: self.fixture.row.update(resolved=True),
            )
        ):
            self.fixture = Fixture(ident=100 + i)
            result, capture = self.go([lambda change=change: change() or "inspect_logs"])
            self.assertEqual("superseded", result["status"])
            self.assertEqual(1, len(capture.requests))
            self.assertFalse(result["evidence"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
