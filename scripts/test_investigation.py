"""No Docker, credentials, SDK or network required."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from investigation import evidence
from investigation.__main__ import poll
from investigation.agent import assess, run_case, validate
from investigation.evidence import cases, instant
from investigation.fixtures import EXPECTED, NOW, Fixture, Scripted, replay, replay_read
from investigation.gemini import SUBMIT
from investigation.handoff import project, snapshot
from investigation.store import Ledger, Limit
from recovery import findings
from recovery.advisory import CRITICAL, POOL, UNKNOWN, contradicted, eligible, supported


class Investigation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.fixture = Fixture()
        self.store = self.open()

    def open(self, site="fixture"):
        db = Ledger(self.path / "state", site, lambda: self.fixture.now)
        self.addCleanup(db.db.close)
        return db

    def poll(self, factory=Scripted):
        return poll(self.store, self.fixture, 60, factory, self.path, lambda: True, read=replay_read)

    def test_day_without_calls_and_quiet_week(self):
        forbidden = Mock(side_effect=AssertionError("provider probe"))
        self.fixture.row["resolved"] = True
        self.store.set("coverage_since", NOW - 7 * 86400)
        self.store.set("last_poll", NOW - 60)
        scans = 0
        for minute in range(1440):
            self.fixture.now = NOW + minute * 60
            if minute % 15 == 0:
                scans += 1
                self.fixture.row.update(state="verified", resolved=True)
            self.assertFalse(self.poll(forbidden))
        self.assertEqual(scans, 96)
        feed = findings.load("fixture", 1, self.fixture.now, self.path / "feed.json")
        self.assertIn(
            "Zero activity", findings.weekly(feed, instant(NOW - 6 * 86400), instant(NOW + 3600))
        )
        self.assertEqual(self.store.today(), 0)
        forbidden.assert_not_called()

    def test_policy_and_changing_evidence(self):
        factory = Mock(side_effect=AssertionError("unnecessary client"))
        for state in (
            "pending",
            "open",
            "settling",
            "deferred",
            "proposal",
            "apply",
            "unverified",
            "resolved",
            "healthy",
            "failed",
        ):
            self.assertFalse(eligible(state, "unknown", True))
        self.fixture.row.update(state="degraded", reason="provider_unavailable", escalated=False)
        self.assertFalse(self.poll(factory))
        self.fixture.row["escalated"] = True
        self.assertTrue(eligible("degraded", "provider_unavailable", True))
        self.fixture.available = False
        self.assertEqual(self.poll(factory)[0]["status"], "no_evidence")
        self.store = self.open()
        self.fixture.row["attempts"] = 50
        self.assertFalse(self.poll(factory))
        for reason in ("changed_source", "archive_disagrees"):
            self.assertTrue(eligible("degraded", reason, False))
        self.fixture.row.update(state="failed", reason="committed_readback_mismatch")
        self.assertEqual(CRITICAL, self.poll(factory)[0]["cause"])
        self.fixture.row.update(state="review", reason="incident_limit")
        self.assertFalse(self.poll(factory))
        self.fixture.row["id"] = 109
        self.assertEqual(self.poll(factory)[0]["status"], "baseline")
        self.fixture.mode = "paused"
        self.assertIsNone(self.poll(factory))
        factory.assert_not_called()

    def test_replay_and_adaptive_selection(self):
        for name, cause in EXPECTED.items():
            result = replay(name)
            self.assertEqual(cause, result["cause"] if result else "skipped")
        for name, tool in (("pressure", "inspect_logs"), ("history", "inspect_history")):
            report = replay(name)
            self.assertEqual(tool, report["evidence"][1]["tool"])
            self.assertEqual(3, report["turns"])
            self.assertEqual(0, report["usage"]["requests"])
        self.assertTrue(replay("scrape")["counterevidence"])

    def test_claim_crash_evidence_and_per_installation_budget(self):
        case = self.fixture.recent(NOW)[0]
        self.assertEqual([], self.store.claim(case))
        self.store.reserve(case, "model")
        self.store.save(case, [dict(id="first")])
        concurrent = self.open()
        self.assertIsNone(concurrent.claim(case))
        second = self.open("other")
        self.assertEqual([], second.claim(case))
        self.assertEqual(0, second.today())
        self.fixture.now += 71
        self.assertEqual([dict(id="first")], concurrent.claim(case))
        with self.assertRaises(evidence.Fenced):
            self.store.reserve(case, "model")
        for _ in range(5):
            concurrent.reserve(case, "model")
        with self.assertRaises(Limit):
            concurrent.reserve(case, "model")
        self.assertEqual(6, concurrent.today())

    def test_correlation_and_resolution_before_work(self):
        row = self.fixture.row
        (case,) = cases([row, dict(row, id=43, channel="1")], NOW)
        self.assertEqual([42, 43], case["members"])
        factory = Mock()
        report = run_case(
            self.store, self.fixture, case, self.fixture.control(), factory, read=replay_read
        )
        self.assertEqual("superseded", report["status"])
        factory.assert_not_called()
        self.assertEqual([], snapshot(self.store, 1, 60)["cases"])

    def test_grounding_requires_time_and_coverage(self):
        report = replay("pressure")
        case, rows = report["case"], report["evidence"]
        self.assertEqual((UNKNOWN, True), assess(case, rows, POOL, [rows[0]["id"]]))
        rows[1]["counts"]["overlap"] = 0
        self.assertEqual((UNKNOWN, True), assess(case, rows, POOL, report["citations"]))
        rows[0]["end"] += 1
        with self.assertRaises(ValueError):
            assess(case, rows, POOL, report["citations"])
        with self.assertRaises(ValueError):
            validate((SUBMIT, {"cause": POOL, "citations": ["other"]}), [SUBMIT], {"id"})
        self.assertFalse(supported(POOL, "outage", "open", {"inspect_collector": {"pending": 30}}))
        self.assertTrue(contradicted(POOL, {"inspect_collector": {"scrape": 0}}))

    def test_malicious_log_payload_is_never_evidence(self):
        data = dict(
            resultType="streams", result=[dict(values=[[NOW, "PRIVATE log https://example.invalid"]])]
        )
        with patch.object(evidence, "request", return_value=data):
            result = evidence.observe(None, {"end": NOW}, "inspect_logs", lambda: None)
        self.assertEqual(("unavailable", {}), result)

    def test_handoff_rejects_untrusted_input(self):
        self.poll()
        file = self.path / "feed.json"
        feed = json.loads(file.read_text())
        self.assertEqual([], feed["cases"])  # scripted never exported
        row = project(replay("pressure"))
        row.update(ai=True, calls=3)
        feed["cases"] = [row]

        def load():
            return findings.load("fixture", 1, NOW, file)

        file.write_text(json.dumps(feed))
        self.assertEqual(feed, load())
        self.assertIsNone(findings.load("other", 1, NOW, file))
        self.assertIsNone(findings.load("fixture", 1, NOW + 999, file))
        for override in (
            dict(subject="Injected"),
            dict(to="other"),
            dict(reason="https://leak"),
            dict(facts={}),
            dict(cause="unknown-urgent"),
            dict(urgency=1),
            dict(ms=True),
        ):
            file.write_text(json.dumps(dict(feed, cases=[dict(row, **override)])))
            self.assertIsNone(load())
        file.write_text("X" * (findings.LIMIT + 1))
        self.assertIsNone(load())
        file.rename(self.path / "other")
        file.symlink_to(self.path / "other")
        self.assertIsNone(load())

    def test_semantic_identity_and_corrections(self):
        row = project(replay("pressure"))
        reordered = dict(row, at=NOW + 1, calls=2, facts=dict(reversed(list(row["facts"].items()))))
        self.assertEqual(
            findings.token("site", row, "finding"), findings.token("site", reordered, "finding")
        )
        self.assertIsNone(findings.change(findings.receipt(row), reordered))
        self.assertEqual(
            "correction", findings.change(findings.receipt(row), project(replay("history")))
        )
        self.assertEqual("update", findings.change(findings.receipt(row), project(replay("mismatch"))))
        self.assertEqual("action", findings.change(None, project(replay("identity"))))
        for name in ("missing", "scrape", "limit"):
            self.assertIsNone(findings.change(None, project(replay(name))))

    def test_half_open_summary_and_carry_over(self):
        row = project(replay("pressure"))
        feed = dict(
            at=NOW,
            since=NOW - 100,
            reviews=[[NOW - 100, [12]], [NOW, []]],
            usage=[[NOW - 10, 10, None], [NOW - 1, None, None], [NOW, 9999, None]],
            cases=[
                dict(row, at=NOW - 8, cause=UNKNOWN),
                dict(row, at=NOW - 2),
                dict(row, id=12, at=NOW - 5, cause=UNKNOWN),
                dict(row, id=13, at=NOW - 1, cause=UNKNOWN, status="failed"),
                dict(row, id=14, at=NOW),
            ],
        )
        body = findings.weekly(feed, instant(NOW - 10), instant(NOW))
        for part in (
            "Distinct cases 3",
            "Probable 1",
            "Insufficient evidence 1",
            "Failed or limited 1",
            "Reviews at end 1",
            "attempts 2",
            "10 known (partial)",
            "Cost unavailable",
        ):
            self.assertIn(part, body)
        self.assertIn("Unavailable", findings.weekly(None, instant(NOW - 10), instant(NOW)))

    def test_review_snapshot_and_pricing_need_complete_usage(self):
        import os
        from types import SimpleNamespace

        from investigation.gemini import cost

        data = SimpleNamespace(
            prompt_token_count=40,
            candidates_token_count=8,
            thoughts_token_count=2,
            total_token_count=50,
            cached_content_token_count=0,
        )
        with patch.dict(
            os.environ,
            {
                "INVESTIGATION_PRICE_MODEL": "synthetic",
                "INVESTIGATION_INPUT_USD_PER_MILLION": "2",
                "INVESTIGATION_OUTPUT_USD_PER_MILLION": "4",
            },
            clear=True,
        ):
            price = cost("synthetic", data)
            self.assertEqual(120000, price)
            self.assertIsNone(cost("different", data))
            data.cached_content_token_count = 1
            self.assertIsNone(cost("synthetic", data))
        feed = dict(
            at=NOW, since=NOW - 100, reviews=[[NOW - 50, []]], usage=[[NOW - 1, 50, price]], cases=[]
        )
        self.assertIn("USD 0.000120", findings.weekly(feed, instant(NOW - 10), instant(NOW)))
        feed["since"] = NOW
        self.assertIn("Cost unavailable", findings.weekly(feed, instant(NOW - 10), instant(NOW)))

    def test_paused_and_oversized_or_stale_results_are_never_sent(self):
        self.poll()
        path = self.path / "feed.json"
        (self.path / "paused").touch()
        self.assertIsNone(findings.load("fixture", 1, NOW, path))
        (self.path / "paused").unlink()
        self.assertIsNone(findings.load("fixture", 2, NOW, path))
        data = project(replay("pressure"))
        data.update(ai=True, calls=3)
        db = Mock()
        db.execute.return_value.fetchall.return_value = [self.fixture.row]
        feed = dict(site="fixture", cases=[data])
        row = dict(
            token=findings.token("fixture", data, "finding"),
            incident=42,
            kind="investigation-finding-pool_pressure",
            investigation=findings.receipt(data),
        )
        self.assertTrue(findings.deliverable(db, row, feed, instant(NOW)))
        db.execute.return_value.fetchall.return_value = []
        self.assertFalse(findings.deliverable(db, row, feed, instant(NOW)))
        self.assertFalse(findings.deliverable(db, row, feed, instant(NOW + 86401)))

    def test_crash_between_read_and_checkpoint_charges_time_and_tool(self):
        case = self.fixture.recent(NOW)[0]
        self.store.claim(case)
        self.store.checkpoint(case, 12000, True)
        self.fixture.now += 71
        other = self.open()
        report = run_case(other, self.fixture, case, self.fixture.control(), Scripted, read=replay_read)
        self.assertGreaterEqual(report["elapsed_ms"], 12000)
        self.assertEqual(report["remaining"]["reads"], 2)
        self.assertEqual(POOL, report["cause"])

    def test_same_playback_schedule_when_investigator_fails_or_is_disabled(self):
        def failed(*_):
            raise ValueError("key PRIVATE_SENTINEL")

        for enabled, factory in ((False, failed), (True, failed), (True, Scripted)):
            self.fixture = Fixture()
            self.store = self.open(str((enabled, factory.__name__)))
            self.fixture.row["reason"] = "open"
            original = dict(self.fixture.row)
            results = poll(
                self.store,
                self.fixture,
                60,
                factory,
                self.path,
                lambda enabled=enabled: enabled,
                read=replay_read,
            )
            self.assertEqual(self.fixture.row, original)
            if enabled and factory is failed:
                self.assertEqual(results[0]["status"], "configuration_error")
                self.assertNotIn("PRIVATE_SENTINEL", json.dumps(results))
            self.assertEqual(self.store.today(), 0)

    def test_scan_at_fractional_detection_time_is_included(self):
        stamp = instant(NOW).replace(microsecond=900001)
        self.fixture.row.update(detected=stamp)
        (case,) = self.fixture.recent(NOW + 1)
        db = evidence.Database(Mock())
        db.rows = Mock(return_value=[dict(started=stamp, main="open")])
        self.assertTrue(db.useful(case))
        self.assertEqual(stamp, db.rows.call_args.args[-1])

    def test_concurrent_replicas_claim_only_one_sender(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        ready = Barrier(2)
        case = self.fixture.recent(NOW)[0]

        def compete():
            store = Ledger(self.path / "state", "fixture", lambda: NOW)
            try:
                ready.wait(timeout=5)
                if store.claim(case) is None:
                    return 0
                store.reserve(case, "mock")
                return 1
            finally:
                store.db.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = [executor.submit(compete) for _ in range(2)]
        self.assertEqual(1, sum(result.result() for result in results))
        self.assertEqual(1, self.store.today())

    def test_synthetic_usage_only_shares_the_installation_budget(self):
        class Counting(Scripted):
            name = "gemini"

            def __init__(self, reserve, usage):
                self.reserve = reserve

            def step(self, *args):
                self.reserve("synthetic")
                return super().step(*args)

        report = replay("pressure", Counting, self.store)
        self.assertEqual(3, self.store.today())
        self.assertTrue(report["synthetic"])
        feed = snapshot(self.store, 1, 60)
        self.assertEqual([], feed["cases"])
        self.assertEqual([], feed["usage"])
        case = self.fixture.recent(NOW)[0]
        self.assertEqual(6, self.store.budget(case)["requests"])
        self.assertEqual([], self.store.claim(case))

    def test_late_integrity_finding_after_two_decisions_is_host_only(self):
        self.poll()
        self.fixture.row.update(state="review", reason="incident_limit")
        self.poll()
        self.fixture.now += 2 * evidence.DAY
        self.fixture.row.update(
            state="failed", reason="committed_readback_mismatch", alerted=instant(self.fixture.now)
        )
        factory = Mock()
        (report,) = self.poll(factory)
        self.assertEqual((CRITICAL, "baseline"), (report["cause"], report["status"]))
        self.assertFalse(self.poll(factory))
        factory.assert_not_called()

    def test_completed_scan_can_supply_previously_missing_evidence(self):
        self.fixture.row.update(state="degraded", reason="provider_throttled")
        self.fixture.available = False
        self.assertEqual("no_evidence", self.poll()[0]["status"])
        self.assertFalse(self.poll())
        self.fixture.available = True
        self.store = self.open()
        (report,) = self.poll()
        self.assertEqual(3, report["turns"])
        self.assertFalse(self.poll())

    def test_degraded_limits_and_pending_verification_are_explained_locally(self):
        factory = Mock()
        for i, reason in enumerate(
            (
                "coverage_limit",
                "observation_limit",
                "row_limit",
                "archive_limit",
                "pending_verification",
            )
        ):
            self.fixture.row.update(id=i + 50, state="degraded", reason=reason)
            self.assertEqual("baseline", self.poll(factory)[0]["status"])
        factory.assert_not_called()

    def test_wrong_mix_is_not_admission_and_missing_is_unknown(self):
        self.fixture.row.update(state="degraded", reason="provider_throttled")
        (case,) = self.fixture.recent(NOW)
        db = evidence.Database(Mock())
        db.scans = Mock(
            return_value=[dict(started=instant(NOW), main=None, mellow=None, rock="verified")]
        )
        db.rows = Mock(return_value=[])
        self.assertFalse(db.useful(case))
        db.scans.return_value[0]["main"] = "provider_throttled"
        self.assertTrue(db.useful(case))
        self.assertNotIn("missing", db.read("inspect_history", case))

    def test_peers_with_simultaneous_reviews_are_not_healthy(self):
        (case,) = Fixture("identity").recent(NOW)
        db = evidence.Database(Mock())
        db.scans = Mock(
            return_value=[
                dict(started=instant(NOW), main="verified", mellow="verified", rock="verified")
            ]
        )
        db.rows = Mock(
            side_effect=lambda query, *_: (
                [{"channel": "1"}, {"channel": "2"}] if "incidents" in query else []
            )
        )
        self.assertEqual(0, db.read("compare_channels", case)["healthy_peers"])

    def test_evaluation_never_credits_failed_or_invented_citations(self):
        from investigation.fixtures import score

        class Invalid(Scripted):
            def step(self, *_):
                return SUBMIT, dict(cause=POOL, citations=["invented"])

        for factory in (Invalid, Mock(side_effect=ValueError())):
            report = replay("scrape", factory)
            result = score(report, UNKNOWN)
            self.assertFalse(result["correct"] or result["abstained"] or result["citations"])
            self.assertEqual(result["unsupported"], factory is Invalid)

    def test_unknown_metrics_and_unrelated_log_buckets_fail_closed(self):
        series = [
            dict(metric=dict(signal=key, job="app"), value=[NOW, "1"])
            for key in ("age_0", "sample_age_0")
        ]
        with patch.object(evidence, "request", return_value=dict(resultType="vector", result=series)):
            self.assertEqual(
                ("unavailable", {}),
                evidence.observe(None, {"end": NOW}, "inspect_collector", lambda: None),
            )
        facts = project(replay("pressure"))["facts"]
        del facts["inspect_logs"]["tracking"]
        self.assertFalse(supported(POOL, "outage", "open", facts))

    def test_expired_claim_cannot_resume_after_control_revision_change(self):
        class Crash(BaseException):
            pass

        class Crashing(Scripted):
            def step(self, *_):
                raise Crash

        with self.assertRaises(Crash):
            self.poll(Crashing)
        self.fixture.now += 71
        self.fixture.revision += 2
        self.store = self.open()
        factory = Mock()
        self.assertEqual("superseded", self.poll(factory)[0]["status"])
        factory.assert_not_called()

    def test_same_cause_pending_notice_cannot_outlive_source_version(self):
        record = project(replay("pressure"))
        record.update(ai=True, calls=3)
        pending = dict(
            token=findings.token("fixture", record, "finding"),
            incident=42,
            kind="investigation-finding-pool_pressure",
            investigation=dict(binding="old"),
        )
        self.fixture.row["confirmed"] = 42
        db = Mock()
        db.execute.return_value.fetchall.return_value = [self.fixture.row]
        record["version"] = self.fixture.recent(NOW)[0]["version"]
        feed = dict(site="fixture", cases=[record])
        self.assertFalse(findings.deliverable(db, pending, feed, instant(NOW)))

    def test_dispatch_does_not_issue_one_query_per_stale_notice(self):
        row = project(replay("pressure"))
        db = Mock()
        db.execute.return_value.fetchall.return_value = []
        feed = dict(site="fixture", cases=[dict(row, id=i, members=[i]) for i in range(1, 257)])
        enqueue = Mock()
        findings.enqueue_next(db, Mock(), feed, instant(NOW), enqueue)
        enqueue.assert_not_called()
        self.assertLessEqual(db.execute.call_count, 2)

    def test_disjoint_observations_cannot_withdraw_a_report(self):
        from datetime import UTC

        prior = findings.receipt(project(replay("pressure")))
        current = project(replay("history"))
        for key in ("at", "start", "end"):
            current[key] += 7200
        self.assertEqual("update", findings.change(prior, current))
        self.assertIsNone(findings.change(prior, dict(current, cause=UNKNOWN)))
        critical = project(replay("mismatch"))
        subject, body = findings.message(critical, findings.change(prior, critical), prior, UTC)
        self.assertIn("Update", subject)
        self.assertNotIn("withdrawn", body)

    def test_stalled_reader_cannot_block_mail_or_spawn_unbounded_threads(self):
        from threading import Event

        stalled = Event()

        def read(*_):
            stalled.wait(2)
            return {"stale": True}

        with patch.object(findings, "load", side_effect=read) as loader:
            try:
                self.assertIsNone(findings.bounded_load("fixture", 1, NOW))
                self.assertIsNone(findings.bounded_load("fixture", 1, NOW))
                self.assertEqual(1, loader.call_count)
            finally:
                stalled.set()

    def test_long_lived_cases_do_not_regain_budget_when_reports_expire(self):
        self.poll()
        self.fixture.now += 31 * evidence.DAY
        self.assertFalse(self.poll())
        self.assertEqual([], self.store.jobs(42))
        self.fixture.row.update(
            state="failed", reason="committed_readback_mismatch", alerted=instant(self.fixture.now)
        )
        (critical,) = self.poll()
        self.assertEqual(CRITICAL, critical["cause"])
        self.assertEqual(0, critical["usage"]["requests"])

    def test_bounded_pages_reach_an_old_unseen_transition(self):
        rows = [dict(self.fixture.row, id=i, detected=instant(NOW - 60 + i)) for i in range(1, 49)]
        rows.append(
            dict(
                self.fixture.row,
                id=49,
                state="failed",
                reason="committed_readback_mismatch",
                alerted=instant(NOW),
            )
        )
        db = evidence.Database(Mock())
        db.rows = Mock(side_effect=[rows, rows[-1:]])
        self.assertEqual(48, len(db.recent(NOW)))
        cursor = db.next_page
        self.assertEqual(cursor[1], 48)
        (tail,) = db.recent(NOW, cursor=cursor)
        self.assertEqual(49, tail["id"])
        self.assertIsNone(db.next_page)

    def test_paid_evaluation_does_not_replace_operational_status(self):
        self.poll()
        replay("identity", Scripted, self.store)
        self.assertEqual(self.store.status()["last_case"], 42)

    def test_weekly_requires_valid_identities_including_review_snapshot(self):
        row = project(replay("pressure"))
        db = Mock()
        db.execute.return_value.fetchall.return_value = [dict(id=42, channel="0")]
        feed = dict(cases=[row], reviews=[[NOW, []]])
        self.assertEqual(feed, findings.historical_feed(db, feed, instant(NOW + 1)))
        feed["reviews"] = [[NOW, [500]]]
        self.assertIsNone(findings.historical_feed(db, feed, instant(NOW + 1)))
        feed.update(reviews=[], cases=[dict(row, channels=["1"])])
        self.assertIsNone(findings.historical_feed(db, feed, instant(NOW + 1)))

    def test_weak_alternative_does_not_disprove_the_original_claim(self):
        row = project(replay("pressure"))
        prior = findings.receipt(row)
        weak = dict(row, cause=UNKNOWN, status="failed", facts={"inspect_history": {"throttled": 1}})
        self.assertIsNone(findings.change(prior, weak))
        weak["facts"] = {"inspect_collector": {"scrape": 1, "fresh": 3}}
        self.assertEqual("correction", findings.change(prior, weak))

    def test_quick_pause_resume_during_request_fences_result(self):
        path = self.path

        class Interrupted(Scripted):
            def step(self, *_):
                (path / "generation").write_text("1" * 32)
                return "inspect_history", {}

        with self.assertRaises(evidence.Fenced):
            self.poll(Interrupted)
        report = json.loads(self.store.jobs(42)[0]["report"])
        self.assertEqual(report["status"], "superseded")
        self.assertEqual(report["evidence"], [])
        self.assertFalse((path / "feed.json").exists())

    def test_wrong_status_for_host_only_critical_is_rejected(self):
        row = project(replay("mismatch"))
        self.assertTrue(findings.valid(row, NOW))
        for update in (
            dict(status="failed"),
            dict(calls=1),
            dict(status="completed", calls=1, ai=True),
        ):
            self.assertFalse(findings.valid(dict(row, **update), NOW))
