"""Regression tests for production configuration and readiness safeguards."""

from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase

from config.settings import (
    _build_cache_config,
    _build_csrf_origins,
    _build_database_config,
    _normalize_base_domain,
    _resolve_secret_key,
)


class ProductionConfigurationTests(SimpleTestCase):
    def test_domain_requires_valid_dns_labels(self):
        self.assertEqual(_normalize_base_domain(" Veloce.Example. "), "veloce.example")
        for invalid in ("bad..example", "-bad.example", "bad_.example", "https://veloce.example"):
            with self.subTest(invalid=invalid), self.assertRaises(ImproperlyConfigured):
                _normalize_base_domain(invalid)

    @patch.dict("os.environ", {"DJANGO_SECRET_KEY": "replace-with-a-long-random-secret-key-32-chars-min"})
    def test_example_secret_rejected_in_production(self):
        with self.assertRaises(ImproperlyConfigured):
            _resolve_secret_key(False)

    @patch.dict("os.environ", {"DJANGO_CSRF_TRUSTED_ORIGINS": "https://*.veloce.example"})
    def test_tenant_wildcard_csrf_trust_rejected(self):
        with self.assertRaises(ImproperlyConfigured):
            _build_csrf_origins("veloce.example", False)

    def test_production_rate_limits_require_shared_cache(self):
        with self.assertRaises(ImproperlyConfigured):
            _build_cache_config("", False)
        self.assertIn("RedisCache", _build_cache_config("redis://localhost/1", False)["BACKEND"])

    def test_production_database_must_use_tls(self):
        with self.assertRaises(ImproperlyConfigured):
            _build_database_config("postgres://user:pass@db.example/data?sslmode=disable", Path("."), False)
        db = _build_database_config("postgres://user:pass@db.example/data", Path("."), False)
        self.assertEqual(db["OPTIONS"]["sslmode"], "require")


class ReadinessTests(TestCase):
    def test_readiness_checks_cache(self):
        self.assertEqual(self.client.get("/health/").status_code, 200)
        with patch("config.urls.cache.get", return_value=None):
            self.assertEqual(self.client.get("/health/").status_code, 503)
