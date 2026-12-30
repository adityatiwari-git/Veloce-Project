"""Unit tests for Portfolio slug validation, indexes, and lifecycle rules."""

from datetime import timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.portfolios.models import (
    RESERVED_SLUGS,
    Portfolio,
    validate_portfolio_slug,
)
from apps.portfolios.services import extract_subdomain_slug

User = get_user_model()


class PortfolioSlugValidationTests(TestCase):
    """Tests covering slug normalization, format rules, reserved words, and indexes."""

    def setUp(self) -> None:
        """Create a test owner for portfolio validation checks."""
        self.user = User.objects.create_user(
            username="alice",
            password="test-password-123",
        )

    def test_valid_slugs_pass_validation(self) -> None:
        """Accept valid lowercase slugs across allowed lengths and hyphens."""
        valid_slugs = ["abc", "rahul-dev", "dev-01", "a" + "b" * 28 + "c"]
        for slug in valid_slugs:
            with self.subTest(slug=slug):
                portfolio = Portfolio(owner=self.user, slug=slug)
                portfolio.full_clean()
                self.assertEqual(portfolio.slug, slug)

    def test_uppercase_slug_is_normalized_on_full_clean(self) -> None:
        """Normalize uppercase letters and surrounding spaces during full_clean."""
        portfolio = Portfolio(owner=self.user, slug="  Rahul-Dev  ")
        portfolio.full_clean()
        self.assertEqual(portfolio.slug, "rahul-dev")

    def test_uppercase_slug_is_normalized_on_save(self) -> None:
        """Persist slugs in lowercase even when saved directly without full_clean."""
        portfolio = Portfolio.objects.create(owner=self.user, slug="  My-Site  ")
        portfolio.refresh_from_db()
        self.assertEqual(portfolio.slug, "my-site")

    def test_invalid_slug_length_and_characters_rejected(self) -> None:
        """Reject slugs outside 3-30 chars, with bad hyphens, or invalid characters."""
        invalid_slugs = [
            "",
            "a",
            "ab",
            "a" * 31,
            "-abc",
            "abc-",
            "my_site",
            "my.site",
            "my site",
            "a@b",
        ]
        for slug in invalid_slugs:
            with self.subTest(slug=slug):
                portfolio = Portfolio(owner=self.user, slug=slug)
                with self.assertRaises(ValidationError):
                    portfolio.full_clean()

    def test_all_reserved_slugs_are_rejected(self) -> None:
        """Reject all 17 reserved slugs in both lowercase and uppercase forms."""
        self.assertEqual(len(RESERVED_SLUGS), 17)
        for slug in sorted(RESERVED_SLUGS):
            for candidate in (slug, slug.upper()):
                with self.subTest(slug=candidate):
                    portfolio = Portfolio(owner=self.user, slug=candidate)
                    with self.assertRaises(ValidationError) as ctx:
                        portfolio.full_clean()
                    self.assertIn("reserved subdomain", str(ctx.exception))

    def test_non_string_slug_rejected_by_validator(self) -> None:
        """Reject non-string values passed directly to validate_portfolio_slug."""
        with self.assertRaises(ValidationError):
            validate_portfolio_slug(123)  # type: ignore[arg-type]

    def test_expected_indexes_exist(self) -> None:
        """Confirm slug is unique/indexed and (status, expires_at) has a composite index."""
        slug_field = Portfolio._meta.get_field("slug")
        self.assertTrue(slug_field.unique)
        self.assertTrue(slug_field.db_index)
        index_fields = [tuple(idx.fields) for idx in Portfolio._meta.indexes]
        self.assertIn(("status", "expires_at"), index_fields)


class PortfolioLifecycleTests(TestCase):
    """Tests covering Portfolio.is_live and Portfolio.activate renewal behavior."""

    def setUp(self) -> None:
        """Create a test owner for lifecycle state transitions."""
        self.user = User.objects.create_user(
            username="bob",
            password="test-password-123",
        )

    def _make_portfolio(self, slug: str, **kwargs: Any) -> Portfolio:
        """Create and return a portfolio instance with optional overrides."""
        return Portfolio.objects.create(owner=self.user, slug=slug, **kwargs)

    def test_is_live_for_all_states(self) -> None:
        """Return True only when status is ACTIVE and expires_at is in the future."""
        now = timezone.now()
        cases = [
            ("draft-case", Portfolio.Status.DRAFT, None, False),
            ("live-case", Portfolio.Status.ACTIVE, now + timedelta(days=5), True),
            ("past-active", Portfolio.Status.ACTIVE, now - timedelta(seconds=1), False),
            ("null-active", Portfolio.Status.ACTIVE, None, False),
            ("expired-case", Portfolio.Status.EXPIRED, now + timedelta(days=5), False),
            ("suspended-case", Portfolio.Status.SUSPENDED, now + timedelta(days=5), False),
        ]
        for slug, status, expires_at, expected in cases:
            with self.subTest(slug=slug):
                portfolio = self._make_portfolio(slug, status=status, expires_at=expires_at)
                self.assertEqual(portfolio.is_live, expected)

    def test_activate_from_draft_sets_30_days(self) -> None:
        """Activate a DRAFT portfolio for 30 days starting from now."""
        portfolio = self._make_portfolio("draft-activate")
        before = timezone.now()
        portfolio.activate(30)
        after = timezone.now()
        portfolio.refresh_from_db()
        self.assertEqual(portfolio.status, Portfolio.Status.ACTIVE)
        self.assertTrue(portfolio.is_live)
        assert portfolio.expires_at is not None
        self.assertGreaterEqual(portfolio.expires_at, before + timedelta(days=30))
        self.assertLessEqual(portfolio.expires_at, after + timedelta(days=30))

    def test_early_renewal_stacks_from_existing_expiry(self) -> None:
        """Stack 90 renewal days onto the existing future expiry timestamp."""
        portfolio = self._make_portfolio("early-renew")
        portfolio.activate(30)
        first_expiry = portfolio.expires_at
        assert first_expiry is not None
        portfolio.activate(90)
        portfolio.refresh_from_db()
        self.assertEqual(portfolio.status, Portfolio.Status.ACTIVE)
        self.assertEqual(portfolio.expires_at, first_expiry + timedelta(days=90))

    def test_reactivate_from_past_expiry_starts_from_now(self) -> None:
        """Reset expiry window from now when renewing an already-expired portfolio."""
        past = timezone.now() - timedelta(days=5)
        portfolio = self._make_portfolio(
            "reactivate-past",
            status=Portfolio.Status.ACTIVE,
            expires_at=past,
        )
        before = timezone.now()
        portfolio.activate(30)
        after = timezone.now()
        portfolio.refresh_from_db()
        self.assertEqual(portfolio.status, Portfolio.Status.ACTIVE)
        assert portfolio.expires_at is not None
        self.assertGreaterEqual(portfolio.expires_at, before + timedelta(days=30))
        self.assertLessEqual(portfolio.expires_at, after + timedelta(days=30))

    def test_activate_suspended_raises_value_error(self) -> None:
        """Block activation when a portfolio has been suspended for abuse control."""
        portfolio = self._make_portfolio("suspended-block")
        portfolio.suspend()
        with self.assertRaises(ValueError):
            portfolio.activate(30)
        portfolio.refresh_from_db()
        self.assertEqual(portfolio.status, Portfolio.Status.SUSPENDED)
        self.assertIsNone(portfolio.expires_at)

    def test_activate_non_positive_duration_raises_value_error(self) -> None:
        """Reject zero or negative duration_days values on activate."""
        portfolio = self._make_portfolio("bad-duration")
        for days in (0, -7):
            with self.subTest(days=days):
                with self.assertRaises(ValueError):
                    portfolio.activate(days)


class SubdomainExtractionTests(TestCase):
    """Tests for extract_subdomain_slug host header parsing rules."""

    def test_valid_subdomain_hosts_extract_lowercase_slug(self) -> None:
        """Strip port, trailing dot, and uppercase letters from valid tenant hosts."""
        cases = [
            ("rahul.lvh.me", "rahul"),
            ("rahul.lvh.me:8000", "rahul"),
            ("RAHUL-DEV.LVH.ME:8000", "rahul-dev"),
            ("rahul.lvh.me.", "rahul"),
        ]
        for host, expected in cases:
            with self.subTest(host=host):
                self.assertEqual(extract_subdomain_slug(host, "lvh.me"), expected)

    def test_non_tenant_and_reserved_hosts_return_none(self) -> None:
        """Return None for bare, local, nested, unrelated, and reserved hosts."""
        invalid_hosts = [
            "lvh.me",
            "lvh.me:8000",
            "www.lvh.me",
            "localhost",
            "localhost:8000",
            "127.0.0.1",
            "127.0.0.1:8000",
            "a.b.lvh.me",
            "example.com",
            "",
        ]
        invalid_hosts.extend(f"{slug}.lvh.me" for slug in sorted(RESERVED_SLUGS))
        for host in invalid_hosts:
            with self.subTest(host=host):
                self.assertIsNone(extract_subdomain_slug(host, "lvh.me"))


@override_settings(
    BASE_DOMAIN="lvh.me",
    SITE_NAME="Veloce",
    MAIN_SITE_URL="http://lvh.me:8000",
    ALLOWED_HOSTS=["lvh.me", ".lvh.me", "localhost", "127.0.0.1"],
)
class SubdomainViewTests(TestCase):
    """Integration tests for subdomain routing, status gates, XSS, and link safety."""

    def setUp(self) -> None:
        """Create a user for subdomain view tests."""
        self.user = User.objects.create_user(
            username="tenant-owner",
            password="test-password-123",
        )

    def _create_portfolio(self, slug: str, status: str, **kwargs: Any) -> Portfolio:
        """Create a portfolio for subdomain HTTP request tests."""
        return Portfolio.objects.create(owner=self.user, slug=slug, status=status, **kwargs)

    def test_live_subdomain_renders_minimal_theme_and_viral_footer(self) -> None:
        """Serve HTTP 200 with Minimal content and ?ref=<slug> footer for live sites."""
        self._create_portfolio(
            "live-dev",
            Portfolio.Status.ACTIVE,
            expires_at=timezone.now() + timedelta(days=10),
            site_json={
                "name": "Priya Nair",
                "headline": "Frontend Developer",
                "skills": ["HTML", "CSS"],
            },
        )
        response = self.client.get("/", HTTP_HOST="live-dev.lvh.me:8000")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Priya Nair")
        self.assertContains(response, "Frontend Developer")
        self.assertContains(response, "Built with Veloce")
        self.assertContains(response, "http://lvh.me:8000/?ref=live-dev")

    def test_expired_and_past_expiry_active_return_410_without_leaking_content(self) -> None:
        """Return HTTP 410 soft-expiry page without exposing site_json text."""
        secret = "SECRET-RESUME-TEXT-410"
        past = timezone.now() - timedelta(days=1)
        self._create_portfolio(
            "old-expired",
            Portfolio.Status.EXPIRED,
            expires_at=past,
            site_json={"name": secret},
        )
        self._create_portfolio(
            "stale-active",
            Portfolio.Status.ACTIVE,
            expires_at=past,
            site_json={"name": secret},
        )
        for slug in ("old-expired", "stale-active"):
            with self.subTest(slug=slug):
                response = self.client.get("/", HTTP_HOST=f"{slug}.lvh.me:8000")
                self.assertEqual(response.status_code, 410)
                self.assertNotContains(response, secret, status_code=410)

    def test_draft_and_unknown_slugs_return_404_without_leaking_content(self) -> None:
        """Return HTTP 404 for unknown subdomains and unpublished DRAFT portfolios."""
        secret = "SECRET-DRAFT-TEXT-404"
        self._create_portfolio("draft-dev", Portfolio.Status.DRAFT, site_json={"name": secret})
        draft_response = self.client.get("/", HTTP_HOST="draft-dev.lvh.me:8000")
        self.assertEqual(draft_response.status_code, 404)
        self.assertNotContains(draft_response, secret, status_code=404)
        missing_response = self.client.get("/", HTTP_HOST="missing-dev.lvh.me:8000")
        self.assertEqual(missing_response.status_code, 404)

    def test_suspended_slug_returns_403_without_renew_or_content(self) -> None:
        """Return neutral HTTP 403 page for suspended portfolios."""
        secret = "SECRET-SUSPENDED-TEXT-403"
        self._create_portfolio(
            "bad-site",
            Portfolio.Status.SUSPENDED,
            site_json={"name": secret},
        )
        response = self.client.get("/", HTTP_HOST="bad-site.lvh.me:8000")
        self.assertEqual(response.status_code, 403)
        self.assertNotContains(response, secret, status_code=403)
        self.assertNotContains(response, "reactivate", status_code=403)
        self.assertNotContains(response, "renew", status_code=403)
        self.assertNotContains(response, "Go to Veloce", status_code=403)

    def test_root_domain_health_endpoint_still_resolves(self) -> None:
        """Keep main-site URLs like /health/ working on the bare BASE_DOMAIN."""
        response = self.client.get("/health/", HTTP_HOST="lvh.me:8000")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_xss_is_escaped_and_unsafe_urls_are_stripped(self) -> None:
        """Escape script tags and drop non-https links and project URLs."""
        self._create_portfolio(
            "safe-check",
            Portfolio.Status.ACTIVE,
            expires_at=timezone.now() + timedelta(days=5),
            site_json={
                "name": "<script>alert(1)</script>",
                "links": [
                    {"label": "BadJS", "url": "javascript:alert(1)"},
                    {"label": "BadHTTP", "url": "http://example.com"},
                    {"label": "BadProto", "url": "//evil.example"},
                    {"label": "GoodGitHub", "url": "https://github.com/example"},
                ],
                "projects": [
                    {"title": "Demo", "url": "javascript:alert(2)"},
                ],
            },
        )
        response = self.client.get("/", HTTP_HOST="safe-check.lvh.me:8000")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertNotContains(response, "javascript:alert")
        self.assertNotContains(response, "http://example.com")
        self.assertNotContains(response, "//evil.example")
        self.assertContains(response, "https://github.com/example")


class SeedDemoCommandTests(TestCase):
    """Tests for the DEBUG-only seed_demo_portfolios management command."""

    @override_settings(DEBUG=False)
    def test_refuses_to_run_when_debug_is_false(self) -> None:
        """Raise CommandError if seed_demo_portfolios is run with DEBUG=False."""
        with self.assertRaises(CommandError):
            call_command("seed_demo_portfolios")

    @override_settings(DEBUG=True, BASE_DOMAIN="lvh.me")
    def test_seeds_demo_portfolios_idempotently(self) -> None:
        """Create or update exactly three demo portfolios across repeated runs."""
        call_command("seed_demo_portfolios")
        call_command("seed_demo_portfolios")
        self.assertEqual(
            Portfolio.objects.filter(
                slug__in=["demo-live", "demo-expired", "demo-suspended"]
            ).count(),
            3,
        )
