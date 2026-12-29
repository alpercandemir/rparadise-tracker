import copy
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from recovery import config, history, mail, policy
from recovery_demo.fixtures import CLOCK, playlist

UTC = timezone.utc


def broadcasts(channel="0"):
    url = history.archive.request_url(channel, None)
    records = history.archive.normalize_page(
        {"song": playlist()[channel]}, channel, None, url, CLOCK.isoformat()
    )
    return [history.Broadcast.parse(r, channel) for r in reversed(records)]


def observation(b, seconds=15):
    return dict(
        channel=b.record["channel"],
        rp_source_key=None,
        artist="Artist",
        title=b.identity[1],
        album="Album",
        rp_song_id=int(b.record["song_id"]),
        observed_at=b.at + timedelta(seconds=seconds),
    )


class PolicyTest(unittest.TestCase):
    def setUp(self):
        self.history = broadcasts()
        self.a, self.b, self.c, self.d = self.history[1:5]
        self.rows = [observation(self.a), observation(self.d)]

    def gap(self, conflicts=None):
        return policy.classify(
            self.history,
            self.rows,
            conflicts or {},
            self.rows[-1] if self.rows else None,
            CLOCK,
            10,
            self.a.at,
        )[1][0]

    def test_parity_and_independent_channels(self):
        self.assertEqual([self.b.key, self.c.key], self.gap().keys)
        self.assertEqual(history.importer.source_play(self.b.record, "0")[0], self.b.key)
        self.assertEqual(
            "missing", policy.match(self.b, self.c, [dict(observation(self.b), channel="1")], None)
        )
        self.assertEqual(
            "matched_observation",
            policy.match(self.b, self.c, [dict(observation(self.b), title="new")], None),
        )
        self.assertEqual(
            "matched_observation",
            policy.match(self.b, self.c, [dict(observation(self.b), rp_song_id=None)], None),
        )

    def test_exact_boundaries_near_miss_late_and_repeat(self):
        for offset, result in [
            (-61, "missing"),
            (-60, "ambiguous_observation"),
            (0, "matched_observation"),
            (239, "matched_observation"),
            (240, "ambiguous_observation"),
            (299, "ambiguous_observation"),
            (300, "missing"),
        ]:
            with self.subTest(offset=offset):
                self.assertEqual(
                    result, policy.match(self.b, self.c, [observation(self.b, offset)], None)
                )
        self.assertEqual(
            "ambiguous_observation", policy.match(self.b, self.c, [observation(self.b)] * 2, None)
        )
        self.assertEqual("missing", policy.match(self.b, self.c, [observation(self.b, 600)], None))

    def test_empty_contradiction_missing_duration_and_rejection(self):
        self.assertEqual("previous_rejection", self.gap({self.c.key: "previous_rejection"}).reason)
        self.rows.insert(1, dict(observation(self.b), title="other", rp_song_id=999))
        self.assertEqual("ambiguous_observation", self.gap().reason)
        self.rows.clear()
        self.assertEqual("untrusted_boundary", self.gap().reason)
        row = copy.deepcopy(self.b.record)
        row["data"].pop("duration")
        b = history.Broadcast.parse(row, "0")
        self.assertEqual(timedelta(minutes=20), b.end - b.at)
        self.assertEqual("missing_duration", policy.match(b, self.c, [], None))
        row["data"]["year"] = {"invalid": True}
        bad_year = history.Broadcast.parse(row, "0")
        self.assertEqual("invalid_metadata", policy.match(bad_year, self.c, [], None))

    def test_short_omission_limits_settlement_and_kill_switch(self):
        gap = self.gap()
        self.assertEqual("apply", policy.decide(gap, "auto", 20, 20, 2))
        self.assertEqual("review", policy.decide(gap, "auto", 21, 20, 20))
        self.assertEqual("deferred", policy.decide(gap, "auto", 2, 20, 1))
        self.assertEqual("proposal", policy.decide(gap, "observe", 2, 20, 20))
        self.assertNotEqual("apply", policy.decide(gap, "paused", 2, 20, 20))
        short = copy.deepcopy(self.b.record)
        short["data"]["duration"] = 5000
        self.assertEqual("missing", policy.match(history.Broadcast.parse(short, "0"), self.c, [], None))
        self.assertEqual(
            "settling",
            policy.classify(
                self.history,
                self.rows,
                {},
                self.rows[-1],
                self.d.at + timedelta(minutes=9),
                10,
                self.a.at,
            )[1][0].reason,
        )

    def test_long_play_is_not_an_outage(self):
        songs = broadcasts("1")
        rows = [observation(b) for b in songs]
        self.assertFalse(policy.classify(songs, rows, {}, rows[-1], CLOCK, 10, self.a.at)[1])


class FetchTest(unittest.TestCase):
    def setUp(self):
        self.waits, self.cooldown = [], []
        self.api = history.Provider(lambda: None, self.waits.append, self.cooldown.append, 0)
        self.rows = playlist()["0"]

    def fetch(self, *pages):
        replies = [(200, {}, json.dumps({"song": p}).encode()) for p in pages]
        with patch.object(history, "request", side_effect=replies):
            return self.api.history("0", CLOCK - timedelta(hours=1), CLOCK, [])

    def refresh(self, page, cache=None):
        if cache is None:
            cache = [b.record for b in broadcasts()]
        with patch.object(self.api, "page", return_value=({"song": page}, "new")) as request:
            result = self.api.history("0", CLOCK - timedelta(hours=1), CLOCK, cache)
            request.assert_called_once()
            return result

    def test_refresh_preserves_canonical_keys_and_overlap_with_rating_and_time_changes(self):
        cached = self.fetch(self.rows[:3], self.rows[3:])
        page = copy.deepcopy(self.rows[:3])
        page[1].update(listener_rating=7, ratings_num=49, ratings_dist=[2, 47])
        page[1]["play_time"] -= 500
        page[2]["play_time"] += 499
        result = self.refresh(page, [b.record for b in cached])
        self.assertEqual([b.record for b in cached], [b.record for b in result])
        for b in result:
            self.assertEqual(b.key, history.importer.source_play(b.record, "0")[0])
        # A sequence of individually small adjustments cannot move the reference clock.
        page[1]["play_time"] -= 1
        with self.assertRaisesRegex(history.Incomplete, "changed_source"):
            self.refresh(page, [b.cache_record() for b in result])

    def test_refresh_rejects_material_edits_and_conflicting_events(self):
        row = self.rows[1]
        for edit in [
            dict(play_time=row["play_time"] + 501),
            dict(event="1005"), dict(song_id="700"), dict(album="Other"),
            dict(artist="Other"), dict(duration="200000"), dict(year="1999"),
            dict(unknown=True), dict(listener_rating=9, title="Other"),
            dict(play_time=self.rows[2]["play_time"]),
        ]:
            with self.subTest(edit=edit), self.assertRaises(history.Incomplete):
                self.refresh([self.rows[0], dict(row, **edit), self.rows[2]])
        with self.assertRaises(history.Incomplete):
            self.refresh([self.rows[0], row, dict(row, ratings_num=2)])
        # Replacing the newest event and nudging its timestamp must not hide
        # the missing cached event behind two otherwise compatible rows.
        other = dict(self.rows[0], event="1006", play_time=self.rows[0]["play_time"] + 1)
        with self.assertRaisesRegex(history.Incomplete, "changed_source"):
            self.refresh([other, *self.rows[1:3]])

    def test_ratings_only_and_exact_reversion_keep_the_original_record(self):
        page = copy.deepcopy(self.rows[:3])
        page[1].update(listener_rating=8, ratings_num=4, ratings_dist=[1, 3])
        original = broadcasts()[-2]
        rated = self.refresh(page)
        self.assertEqual(original, rated[-2])
        self.assertEqual(original, self.refresh(self.rows[:3], [b.cache_record() for b in rated])[-2])

    def test_refresh_checks_both_sides_of_settlement_and_near_miss(self):
        page = copy.deepcopy(self.rows[:3])
        page[1]["play_time"] += 500
        data = self.refresh(page)
        _, a, _, c, d, e = data
        rows = [observation(a), observation(d)]
        _, gaps = policy.classify(data, rows, {}, rows[-1], d.at + timedelta(minutes=10), 10, a.at)
        self.assertEqual("settling", gaps[0].reason)
        self.assertEqual("ambiguous_observation", policy.match(c, d, [observation(c, 300.1)], None))
        imported = dict(observation(d, 0), rp_source_key=d.key)
        self.assertEqual("missing", policy.match(c, d, [imported], None))
        self.assertEqual("imported", policy.match(d, e, [imported], None))
        foreign = dict(imported, rp_source_key="bad")
        self.assertEqual("ambiguous_observation", policy.match(c, d, [foreign], None))
        self.assertEqual("ambiguous_event", policy.match(d, e, [foreign], None))

    def test_refresh_cannot_move_an_observation_between_two_broadcasts(self):
        page = copy.deepcopy(self.rows[:3])
        page[1]["play_time"] += 500
        result = self.refresh(page)
        c, d, e = result[-3:]
        row = observation(d, 0.2)
        self.assertEqual("ambiguous_observation", policy.match(c, d, [row], None))
        self.assertEqual("ambiguous_observation", policy.match(d, e, [row], None))
        self.assertEqual("matched_observation", policy.match(d, e, [observation(d, 1)], None))
        self.assertEqual("missing", policy.match(c, d, [], None))
        # A later page can reuse D as part of the cache without fetching D again.
        restored = history.Broadcast.from_cache(d.cache_record(), "0")
        self.assertEqual("ambiguous_observation", policy.match(restored, e, [row], None))

    def test_cursor_and_channel_guards(self):
        for pages in [
            (self.rows[:3], self.rows[2:]),
            (self.rows[:2], self.rows[:2]),
            ([dict(self.rows[0], chan=1)],),
            ([dict(self.rows[0], play_time=0)],),
            (self.rows[:2], []),
            (self.rows[3:],),
        ]:
            with self.subTest(pages=len(pages)), self.assertRaises(history.Incomplete):
                self.fetch(*pages)

    def test_changed_payload_and_stale_cache(self):
        cache = [b.record for b in broadcasts()]
        changed = [dict(self.rows[0], title="changed"), *self.rows[1:]]
        with patch.object(self.api, "page", return_value=({"song": changed}, "checksum")):
            with self.assertRaisesRegex(history.Incomplete, "changed_source"):
                self.api.history("0", CLOCK - timedelta(hours=1), CLOCK, cache)
        with patch.object(
            self.api, "page", side_effect=[({"song": self.rows}, "sum"), ({"song": []}, "sum")]
        ):
            with self.assertRaises(history.Incomplete):
                self.api.history("0", CLOCK - timedelta(days=2), CLOCK, cache)

    def test_partial_catchup_joins_recent_overlap_before_extending_cursor(self):
        with patch.object(history, "MAX_PAGES", 1), self.assertRaises(history.PartialHistory) as raised:
            self.fetch(self.rows[:3])
        cache = [b.record for b in raised.exception.rows]
        with patch.object(
            self.api,
            "page",
            side_effect=[({"song": self.rows[:3]}, "sum"), ({"song": self.rows[3:]}, "sum")],
        ) as pages:
            result = self.api.history("0", CLOCK - timedelta(hours=1), CLOCK, cache)
        self.assertEqual(6, len(result))
        self.assertIn("list_offset=1003", pages.call_args.args[0])

    def test_retry_after_and_bounded_retries(self):
        with patch.object(
            history,
            "request",
            side_effect=[TimeoutError(), (503, {}, b""), (429, {"retry-after": "120"}, b"")],
        ):
            with self.assertRaisesRegex(history.Incomplete, "provider_throttled"):
                self.api.page("test")
        self.assertEqual(0, self.api.remaining)
        self.assertGreaterEqual(self.cooldown[0], 120)

    def test_overlap_uses_verified_keys_and_checksums(self):
        data = self.fetch(self.rows[:3], self.rows[3:])
        self.assertEqual(6, len(data))
        self.assertTrue(all(len(b.record["response_sha256"]) == 64 for b in data))
        with patch.object(self.api, "page", return_value=({"song": self.rows[:3]}, "sum")) as request:
            result = self.api.history("0", CLOCK - timedelta(hours=1), CLOCK, [b.record for b in data])
        self.assertEqual([b.key for b in data], [b.key for b in result])
        request.assert_called_once()


class ScheduleTest(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=True)
    def test_monday_istanbul_with_offset_and_daylight_saving(self):
        cfg = config.Settings()
        deadline = datetime(2026, 12, 14, 6, tzinfo=UTC)
        start, end, due = mail.calendar(cfg, deadline)
        self.assertEqual(datetime(2026, 12, 6, 21, tzinfo=UTC), start)
        self.assertEqual(start, mail.calendar(cfg, deadline - timedelta(seconds=1))[1])
        self.assertEqual(deadline + timedelta(days=7), due)
        cfg.zone = config.ZoneInfo("America/New_York")
        start, end, _ = mail.calendar(cfg, datetime(2026, 3, 9, 14, tzinfo=UTC))
        self.assertEqual(timedelta(hours=167), end.astimezone(UTC) - start.astimezone(UTC))

    @patch.dict(os.environ, {}, clear=True)
    def test_injection_invalid_configuration_and_missing_credentials(self):
        cfg = config.Settings()
        with self.assertRaises(config.Refused):
            cfg.credentials()
        cfg.sender, cfg.to = "worker@example.invalid", "a@example.invalid\r\nBcc: b@example.invalid"
        with self.assertRaises(config.Refused):
            cfg.credentials()
        for name, value in (
            ("WEEKLY_TIME", "25:00"),
            ("SCAN_INTERVAL_SECONDS", "0"),
            ("MAX_AUTO_RECORDS", "9999"),
        ):
            with patch.dict(os.environ, {"RECOVERY_" + name: value}), self.assertRaises(config.Refused):
                config.Settings()


@patch.dict(os.environ, {"RECOVERY_EMAIL_PROVIDER": "smtp"}, clear=True)
class TransportTest(unittest.TestCase):
    def test_timeout_prevents_auto_activation_without_exposing_smtp_details(self):
        with patch.object(mail, "smtp", side_effect=TimeoutError("private address")):
            with self.assertRaises(config.Refused) as error:
                mail.probe(config.Settings())
        self.assertNotIn("private address", str(error.exception))

    def test_authenticated_tls_before_message_and_required_secret(self):
        cfg = config.Settings()
        cfg.sender = cfg.user = "worker@example.invalid"
        cfg.to = "operator@example.invalid"
        cfg.host = "fixture"
        with patch.object(config, "secret", side_effect=config.Refused("missing file")):
            with self.assertRaises(config.Refused):
                mail.smtp(cfg)
        with (
            patch.object(config, "secret", return_value="fixture"),
            patch.object(mail.smtplib, "SMTP") as smtp,
        ):
            mail.smtp(cfg, "message")
            client = smtp.return_value.__enter__.return_value
            self.assertEqual(["starttls", "login", "send_message"], [c[0] for c in client.method_calls])
            self.assertTrue(client.starttls.call_args.kwargs["context"].check_hostname)
