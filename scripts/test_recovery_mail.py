"""Provider selection, delivery uncertainty and outbox fencing. No external traffic."""

import json
import os
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs

from recovery import config, formexpress, mail, mail_http


@patch.dict(os.environ, {"RECOVERY_EMAIL_TO": "operator@example.invalid"}, clear=True)
class DeliveryTest(unittest.TestCase):
    def test_default_uses_express_without_an_smtp_secret(self):
        for env in ({}, {"RECOVERY_EMAIL_PROVIDER": ""}):
            with (
                self.subTest(env=env),
                patch.dict(os.environ, env),
                patch.object(config, "secret", side_effect=AssertionError),
                patch.object(mail, "smtp", side_effect=AssertionError),
                patch.object(mail_http, "submit", return_value=(200, {"success": True})) as submit,
            ):
                cfg = config.Settings()
                self.assertEqual("000form", cfg.provider)
                self.assertIsNone(cfg.credentials())
                for subject in ("Recovered", "Weekly health"):
                    self.assertEqual(
                        ("000form", None), mail.transmit(cfg, subject, "body", "id", Mock())
                    )
                self.assertEqual(2, submit.call_count)

    def settings(self, provider="000form"):
        os.environ["RECOVERY_EMAIL_PROVIDER"] = provider
        cfg = config.Settings()
        if cfg.use_smtp:
            cfg.sender = "backup@example.invalid"
            cfg.host = "smtp.example.invalid"
            cfg.user = "fixture"
        return cfg

    def test_express_preflight_and_single_recipient_form(self):
        cfg = self.settings("000form")
        cfg.to = "alerts+tracker@example.invalid"
        subject, body = "Recovered • 2 plays", "B & C\nArtist = A+B &_cc=unwanted"
        with (
            patch.object(config, "secret", side_effect=AssertionError),
            patch.object(mail_http, "HTTPSConnection") as connect,
        ):
            conn = connect.return_value
            mail.probe(cfg)
            conn.connect.assert_called_once()
            conn.request.assert_not_called()
            response = conn.getresponse.return_value
            response.status, response.length = 200, 0
            response.read.return_value = b'{"success":true}'
            self.assertEqual(("000form", None), mail.transmit(cfg, subject, body, "t", Mock()))
            connect.assert_called_with("000form.com", timeout=6)
            method, path, fields, headers = conn.request.call_args.args
            self.assertEqual(("POST", "/f/alerts%2Btracker@example.invalid"), (method, path))
            self.assertEqual("application/json", headers["Accept"])
            self.assertEqual("application/x-www-form-urlencoded", headers["Content-Type"])
            self.assertEqual(
                {
                    "name": ["Radio Paradise Tracker"],
                    "_subject": [subject],
                    "message": [body],
                    "_captcha": ["false"],
                },
                parse_qs(fields),
            )

    def test_express_verification_required_is_distinct_and_fallback_is_optional(self):
        reply = (
            403,
            {"success": False, "message": "Email not verified. Please verify your email first."},
        )
        with (
            patch.object(mail_http, "submit", return_value=reply),
            patch.object(config, "secret", return_value="fixture"),
            patch.object(mail, "smtp") as smtp,
        ):
            with self.assertRaises(formexpress.VerificationRequired):
                mail.transmit(self.settings("000form"), "s", "b", "t", Mock())
            cfg = self.settings("000form-smtp")
            with self.assertRaises(config.Refused):
                mail.transmit(cfg, "s", "b", "t", Mock(side_effect=[None, None, config.Refused()]))
            smtp.assert_not_called()
            self.assertEqual(("smtp", None), mail.transmit(cfg, "s", "b", "t", Mock()))
            smtp.assert_called_once()
            self.assertEqual(cfg.to, smtp.call_args.args[1]["To"])

    def test_express_redirect_alone_neither_acknowledges_nor_triggers_smtp(self):
        cfg = self.settings("000form-smtp")
        with (
            patch.object(config, "secret", return_value="fixture"),
            patch.object(mail, "smtp") as smtp,
            patch.object(mail_http, "HTTPSConnection") as connect,
        ):
            response = connect.return_value.getresponse.return_value
            response.status, response.length = 200, 0
            response.read.return_value = b'{"redirect":"https://example.invalid/private"}'
            with self.assertRaises(formexpress.RedirectUnconfirmed) as caught:
                mail.transmit(cfg, "s", "b", "t", Mock())
            self.assertNotIn("private", str(caught.exception))
            connect.return_value.request.assert_called_once()
            smtp.assert_not_called()

    def test_express_no_second_send_after_success_or_uncertain_outcome(self):
        cfg = self.settings("000form-smtp")
        with (
            patch.object(config, "secret", return_value="fixture"),
            patch.object(mail, "smtp") as smtp,
            patch.object(mail_http, "HTTPSConnection") as connect,
        ):
            response = connect.return_value.getresponse.return_value
            response.status, response.length = 200, 0
            response.read.return_value = b'{"success":true}'
            self.assertEqual(("000form", None), mail.transmit(cfg, "s", "b", "t", Mock()))
            for status, data in ((200, b'{"success":"true"}'), (302, b""), (408, b""), (503, b"")):
                response.status, response.read.return_value = status, data
                with self.assertRaises(mail_http.Unconfirmed):
                    mail.transmit(cfg, "s", "b", "t", Mock())
            connect.return_value.getresponse.side_effect = TimeoutError()
            with self.assertRaises(mail_http.Unconfirmed):
                mail.transmit(cfg, "s", "b", "t", Mock())
            smtp.assert_not_called()

    def test_default_ignores_inactive_smtp_settings(self):
        with patch.dict(os.environ, {"RECOVERY_SMTP_PORT": "bad", "RECOVERY_EMAIL_FROM": "bad"}):
            self.assertIsNone(config.Settings().credentials())
            with self.assertRaises(config.Refused):
                self.settings("000form-smtp")

    def test_explicit_smtp_never_contacts_express(self):
        cfg = self.settings("smtp")
        with (
            patch.object(config, "secret", return_value="fixture"),
            patch.object(mail, "smtp") as smtp,
            patch.object(mail_http, "HTTPSConnection", side_effect=AssertionError),
        ):
            mail.probe(cfg)
            self.assertEqual(("smtp", None), mail.transmit(cfg, "subject", "body", "t", Mock()))
            self.assertEqual(2, smtp.call_count)
            self.assertEqual(cfg.to, smtp.call_args.args[1]["To"])

    def test_default_preflight_refuses_on_tls_failure_but_configured_fallback_checks_smtp(self):
        with (
            patch.object(mail_http, "HTTPSConnection") as connect,
            patch.object(config, "secret", return_value="fixture"),
            patch.object(mail, "smtp") as smtp,
        ):
            connect.return_value.connect.side_effect = TimeoutError("private")
            with self.assertRaises(config.Refused) as caught:
                mail.probe(config.Settings())
            self.assertNotIn("private", str(caught.exception))
            smtp.assert_not_called()
            cfg = self.settings("000form-smtp")
            mail.probe(cfg)
            smtp.assert_called_once_with(cfg)
            connect.return_value.request.assert_not_called()

    def test_connection_failure_and_explicit_refusal_fall_back_with_stable_id(self):
        cfg = self.settings("000form-smtp")
        with (
            patch.object(config, "secret", return_value="fixture"),
            patch.object(mail, "smtp") as smtp,
            patch.object(mail_http, "HTTPSConnection") as connect,
        ):
            conn = connect.return_value
            conn.connect.side_effect = [TimeoutError(), None]
            response = conn.getresponse.return_value
            response.status, response.length = 200, 0
            response.read.return_value = b'{"success":false}'
            for _ in range(2):
                route, _ = mail.transmit(cfg, "subject", "body", "fixed", Mock())
                self.assertEqual("smtp", route)
                self.assertEqual("<fixed@rp-recovery.invalid>", smtp.call_args.args[1]["Message-ID"])
            conn.request.assert_called_once()
            self.assertEqual(2, smtp.call_count)

    def test_pause_fences_send_and_fallback(self):
        for calls, guards in (
            (0, [None, config.Refused("pause")]),
            (1, [None, None, config.Refused("pause")]),
        ):
            with (
                patch.object(config, "secret", return_value="fixture"),
                patch.object(mail, "smtp") as smtp,
                patch.object(mail_http, "submit", side_effect=mail_http.Rejected()) as submit,
            ):
                with self.assertRaises(config.Refused):
                    mail.transmit(
                        self.settings("000form-smtp"), "s", "b", "token", Mock(side_effect=guards)
                    )
                self.assertEqual(calls, submit.call_count)
                smtp.assert_not_called()

    def test_invalid_settings_and_injected_recipient_fail_before_network(self):
        for unknown in ("other", "other-smtp", "smtp-smtp"):
            with self.assertRaises(config.Refused):
                self.settings(unknown)
        cfg = self.settings()
        cfg.to += "\r\nBcc: extra@example.invalid"
        with patch.object(mail_http, "submit") as submit:
            with self.assertRaises(config.Refused):
                mail.transmit(cfg, "s", "b", "token", Mock())
            submit.assert_not_called()

    def test_pause_after_smtp_login_prevents_fallback_send(self):
        cfg = self.settings("000form-smtp")
        with (
            patch.object(config, "secret", return_value="fixture"),
            patch.object(mail_http, "submit", side_effect=mail_http.Rejected()),
            patch.object(mail.smtplib, "SMTP") as smtp,
        ):
            # Pass admission, the Express submission and the fallback guard. Pause after login.
            guard = Mock(side_effect=[None, None, None, config.Refused("pause")])
            with self.assertRaises(config.Refused):
                mail.transmit(cfg, "subject", "message", "token", guard)
            server = smtp.return_value.__enter__.return_value
            server.login.assert_called_once()
            server.send_message.assert_not_called()

    def test_https_failure_classes_and_redaction(self):
        with patch.object(mail_http, "HTTPSConnection") as connect:
            conn = connect.return_value
            response = conn.getresponse.return_value
            response.length = 0
            for status, body, expected in (
                (403, {"message": "private email not verified"}, formexpress.VerificationRequired),
                (429, {"error": "private"}, mail_http.Rejected),
                (503, {}, mail_http.Unconfirmed),
                (200, "private", mail_http.Unconfirmed),
            ):
                response.status = status
                response.read.return_value = json.dumps(body).encode()
                with self.assertRaises(expected) as caught:
                    mail.transmit(config.Settings(), "s", "b", "token", Mock())
                self.assertNotIn("private", str(caught.exception))
            connect.assert_called_with("000form.com", timeout=6)
            self.assertEqual(4, conn.close.call_count)
