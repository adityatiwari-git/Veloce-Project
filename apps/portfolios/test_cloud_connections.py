"""Provider integration regression tests; never make real network calls."""

import json
from unittest.mock import MagicMock, patch

from django.core.mail import EmailMessage, send_mail
from django.test import SimpleTestCase, override_settings

from config.brevo_email import BrevoEmailBackend
from config.settings import _build_cache_config, _build_database_config
from django.core.exceptions import ImproperlyConfigured
from pathlib import Path


@override_settings(MAILERS={"default": {"BACKEND": "config.brevo_email.BrevoEmailBackend",
                                        "OPTIONS": {"api_key": "test-only", "timeout": 15}}})
class BrevoEmailTests(SimpleTestCase):
    @patch("config.brevo_email.urlopen")
    def test_django_send_mail_uses_https_transactional_api(self, urlopen):
        response = MagicMock()
        response.__enter__.return_value.status = 201
        urlopen.return_value = response
        self.assertEqual(send_mail("Verification", "Test link", "Veloce <support@example.com>", ["user@example.com"]), 1)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.brevo.com/v3/smtp/email")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(json.loads(request.data), {
            "sender": {"email": "support@example.com", "name": "Veloce"},
            "to": [{"email": "user@example.com"}],
            "subject": "Verification", "textContent": "Test link",
        })

    @patch("config.brevo_email.urlopen", side_effect=TimeoutError("private details"))
    def test_errors_are_sanitized_and_fail_silently_is_respected(self, urlopen):
        msg = EmailMessage("Test", "Body", "support@example.com", ["user@example.com"])
        with self.assertRaisesRegex(RuntimeError, "^Brevo transactional email delivery failed.$"):
            BrevoEmailBackend(api_key="test-only").send_messages([msg])
        self.assertEqual(BrevoEmailBackend(api_key="test-only", fail_silently=True).send_messages([msg]), 0)

    @patch("config.brevo_email.urlopen")
    def test_empty_recipients_do_not_send(self, urlopen):
        self.assertEqual(BrevoEmailBackend(api_key="test-only").send_messages([EmailMessage("Test", "Body")]), 0)
        urlopen.assert_not_called()


class CloudConnectionTests(SimpleTestCase):
    def test_neon_pooled_url_disables_server_side_cursors(self):
        cfg = _build_database_config("postgresql://user:pw@ep-example-pooler.neon.tech/veloce?sslmode=require", Path("."), False)
        self.assertTrue(cfg["DISABLE_SERVER_SIDE_CURSORS"])
        self.assertEqual(cfg["OPTIONS"]["sslmode"], "require")
        self.assertFalse(_build_database_config("postgresql://user:pw@ep-example.neon.tech/veloce", Path("."), False)["DISABLE_SERVER_SIDE_CURSORS"])

    def test_external_redis_requires_tls(self):
        with self.assertRaises(ImproperlyConfigured):
            _build_cache_config("redis://secret.example:6379", False)
        self.assertEqual(_build_cache_config("rediss://secret.example:6379", False)["LOCATION"], "rediss://secret.example:6379")
        self.assertEqual(_build_cache_config("redis://127.0.0.1:6379/1", False)["LOCATION"], "redis://127.0.0.1:6379/1")
