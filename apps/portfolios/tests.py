"""Unit tests for Portfolio slug validation, indexes, and lifecycle rules."""

from datetime import timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from apps.portfolios.models import (
    RESERVED_SLUGS,
    Portfolio,
    validate_portfolio_slug,
)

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
