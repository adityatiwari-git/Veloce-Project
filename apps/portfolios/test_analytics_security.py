"""Tests for referral clicks, funnel events, staff analytics, security headers, and cleanup."""

from datetime import timedelta
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.billing.models import PaymentOrder
from apps.portfolios.models import FunnelEvent, Portfolio, ReferralClick

User = get_user_model()


@override_settings(
    BASE_DOMAIN="lvh.me",
    SITE_NAME="Veloce",
    MAIN_SITE_URL="http://lvh.me:8000",
    ALLOWED_HOSTS=["lvh.me", ".lvh.me", "localhost", "127.0.0.1", "testserver"],
)
class AnalyticsSecurityAndCleanupTests(TestCase):
    """Tests covering analytics logging, staff-only access, CSP headers, and cleanup."""

    def setUp(self) -> None:
        """Create a regular user and a staff user for access and cleanup checks."""
        self.user = User.objects.create_user(username="normal-user", password="pw")
        self.staff = User.objects.create_user(username="staff-user", password="pw", is_staff=True)
        self.portfolio = Portfolio.objects.create(owner=self.user, slug="ref-demo")

    def test_landing_logs_referral_click_and_funnel_event(self) -> None:
        """Record ReferralClick and footer_clicked without storing any raw IP field."""
        res = self.client.get("/?ref=ref-demo")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(ReferralClick.objects.filter(slug="ref-demo").exists())
        self.assertTrue(FunnelEvent.objects.filter(event_name="landing_viewed").exists())
        self.assertTrue(FunnelEvent.objects.filter(event_name="footer_clicked").exists())
        field_names = {f.name for f in ReferralClick._meta.fields}
        self.assertNotIn("ip", field_names)
        self.assertNotIn("ip_address", field_names)

    def test_ops_analytics_is_staff_only(self) -> None:
        """Restrict /ops/analytics/ to staff users while allowing staff HTTP 200."""
        self.assertEqual(self.client.get("/ops/analytics/").status_code, 302)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/ops/analytics/").status_code, 302)
        self.client.force_login(self.staff)
        res = self.client.get("/ops/analytics/")
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Operations analytics")

    def test_security_headers_and_billing_csp(self) -> None:
        """Attach baseline security headers and allow Razorpay CSP on billing routes."""
        home = self.client.get("/")
        self.assertEqual(home["X-Content-Type-Options"], "nosniff")
        self.assertEqual(home["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertEqual(home["X-Frame-Options"], "DENY")
        self.assertNotIn("checkout.razorpay.com", home["Content-Security-Policy"])
        self.client.force_login(self.user)
        preview_frame = self.client.get(f"/preview/{self.portfolio.pk}/render/")
        self.assertEqual(preview_frame["X-Frame-Options"], "SAMEORIGIN")
        checkout = self.client.get(f"/billing/checkout/{self.portfolio.pk}/")
        self.assertIn("checkout.razorpay.com", checkout["Content-Security-Policy"])

    def test_cleanup_command_dry_run_and_apply_preserves_billed(self) -> None:
        """Delete only unbilled portfolios older than 60 days when --apply is passed."""
        old = timezone.now() - timedelta(days=75)
        unbilled = Portfolio.objects.create(owner=self.user, slug="old-unbilled", status=Portfolio.Status.EXPIRED, expires_at=old)
        billed = Portfolio.objects.create(owner=self.user, slug="old-billed", status=Portfolio.Status.EXPIRED, expires_at=old)
        recent = Portfolio.objects.create(owner=self.user, slug="recent-exp", status=Portfolio.Status.EXPIRED, expires_at=timezone.now() - timedelta(days=10))
        PaymentOrder.objects.create(user=self.user, portfolio=billed, razorpay_order_id="ord_keep_1", amount_paise=900, duration_days=30, is_paid=True)
        out = StringIO()
        call_command("cleanup_expired_portfolios", stdout=out)
        self.assertTrue(Portfolio.objects.filter(pk=unbilled.pk).exists())
        call_command("cleanup_expired_portfolios", "--apply", stdout=out)
        self.assertFalse(Portfolio.objects.filter(pk=unbilled.pk).exists())
        self.assertTrue(Portfolio.objects.filter(pk=billed.pk).exists())
        self.assertTrue(Portfolio.objects.filter(pk=recent.pk).exists())
