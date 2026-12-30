"""Unit tests for PaymentOrder models, Razorpay orders, HMAC checks, and webhooks."""

import hashlib
import hmac
import json
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.billing.models import PaymentOrder
from apps.billing.services import (
    PaymentError,
    create_razorpay_order,
    fulfill_payment_order,
)
from apps.portfolios.models import Portfolio

User = get_user_model()


class PaymentOrderTests(TestCase):
    """Tests covering PaymentOrder creation, paise amounts, and uniqueness."""

    def setUp(self) -> None:
        """Create a test user and portfolio for payment order checks."""
        self.user = User.objects.create_user(username="carol", password="pw")
        self.portfolio = Portfolio.objects.create(owner=self.user, slug="carol-dev")

    def test_create_30_day_order_defaults(self) -> None:
        """Store 30-day order amount in paise with default unpaid state."""
        order = PaymentOrder.objects.create(
            user=self.user, portfolio=self.portfolio, razorpay_order_id="order_30d_001",
            amount_paise=900, duration_days=PaymentOrder.DurationDays.MONTH,
        )
        self.assertEqual(order.amount_paise, 900)
        self.assertEqual(order.duration_days, 30)
        self.assertFalse(order.is_paid)
        self.assertIsNone(order.paid_at)

    def test_create_90_day_order_stores_paise(self) -> None:
        """Store 90-day order amount in paise with default unpaid state."""
        order = PaymentOrder.objects.create(
            user=self.user, portfolio=self.portfolio, razorpay_order_id="order_90d_001",
            amount_paise=1900, duration_days=PaymentOrder.DurationDays.QUARTER,
        )
        self.assertEqual(order.amount_paise, 1900)
        self.assertEqual(order.duration_days, 90)
        self.assertFalse(order.is_paid)

    def test_duplicate_razorpay_order_id_raises_integrity_error(self) -> None:
        """Enforce database uniqueness on razorpay_order_id."""
        PaymentOrder.objects.create(
            user=self.user, portfolio=self.portfolio, razorpay_order_id="order_dup_001",
            amount_paise=900, duration_days=PaymentOrder.DurationDays.MONTH,
        )
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                PaymentOrder.objects.create(
                    user=self.user, portfolio=self.portfolio, razorpay_order_id="order_dup_001",
                    amount_paise=900, duration_days=PaymentOrder.DurationDays.MONTH,
                )

    def test_razorpay_order_id_field_is_unique_and_indexed(self) -> None:
        """Confirm razorpay_order_id keeps unique and db_index enabled."""
        field = PaymentOrder._meta.get_field("razorpay_order_id")
        self.assertTrue(field.unique)
        self.assertTrue(field.db_index)

    def test_str_reflects_payment_state(self) -> None:
        """Display PENDING or PAID status in PaymentOrder string output."""
        order = PaymentOrder.objects.create(
            user=self.user, portfolio=self.portfolio, razorpay_order_id="order_str_001",
            amount_paise=900, duration_days=PaymentOrder.DurationDays.MONTH,
        )
        self.assertIn("PENDING", str(order))
        order.is_paid = True
        self.assertIn("PAID", str(order))

    def test_portfolio_with_payment_order_is_protected(self) -> None:
        """Prevent deleting a portfolio referenced by PaymentOrder rows."""
        PaymentOrder.objects.create(
            user=self.user, portfolio=self.portfolio, razorpay_order_id="order_protect_1",
            amount_paise=900, duration_days=PaymentOrder.DurationDays.MONTH,
        )
        with self.assertRaises(ProtectedError):
            self.portfolio.delete()


@override_settings(
    RAZORPAY_KEY_ID="rzp_test_123",
    RAZORPAY_KEY_SECRET="rzp_secret_123",
    RAZORPAY_WEBHOOK_SECRET="wh_secret_123",
    PLAN_30D_PAISE=900,
    PLAN_90D_PAISE=1900,
    BASE_DOMAIN="lvh.me",
    ALLOWED_HOSTS=["lvh.me", ".lvh.me", "testserver"],
)
class BillingWorkflowTests(TestCase):
    """Tests covering mocked Razorpay orders, webhook HMAC, idempotency, and dev fallback."""

    def setUp(self) -> None:
        """Create a test user, portfolio, and pending payment order."""
        self.user = User.objects.create_user(username="payer", password="pw")
        self.portfolio = Portfolio.objects.create(owner=self.user, slug="pay-site")
        self.order = PaymentOrder.objects.create(
            user=self.user, portfolio=self.portfolio, portfolio_slug_snapshot="pay-site",
            razorpay_order_id="order_live_1", amount_paise=900, duration_days=30,
        )

    def _sign_webhook(self, body: bytes, secret: str = "wh_secret_123") -> str:
        """Compute HMAC-SHA256 hex signature matching Razorpay webhooks."""
        return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()

    @patch("apps.billing.services._get_razorpay_client")
    def test_create_razorpay_order_uses_sdk_and_refuses_suspended(self, mock_cli: MagicMock) -> None:
        """Create remote Razorpay order and refuse suspended portfolios."""
        mock_cli.return_value.order.create.return_value = {"id": "order_remote_99"}
        created = create_razorpay_order(self.user, self.portfolio, 90)
        self.assertEqual(created.razorpay_order_id, "order_remote_99")
        self.assertEqual(created.amount_paise, 1900)
        self.portfolio.suspend()
        with self.assertRaises(PaymentError):
            create_razorpay_order(self.user, self.portfolio, 30)

    def test_webhook_rejects_bad_hmac_and_is_idempotent_on_duplicate(self) -> None:
        """Reject invalid signatures and avoid double-stacking on duplicate webhooks."""
        payload = {
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"id": "pay_1", "order_id": "order_live_1", "amount": 900}}},
        }
        body = json.dumps(payload).encode("utf-8")
        bad = self.client.post("/billing/webhook/", body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE="bad")
        self.assertEqual(bad.status_code, 400)
        sig = self._sign_webhook(body)
        ok1 = self.client.post("/billing/webhook/", body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE=sig)
        self.assertEqual(ok1.status_code, 200)
        self.assertTrue(ok1.json()["activated"])
        self.portfolio.refresh_from_db()
        first_expiry = self.portfolio.expires_at
        ok2 = self.client.post("/billing/webhook/", body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE=sig)
        self.assertEqual(ok2.status_code, 200)
        self.assertFalse(ok2.json()["activated"])
        self.portfolio.refresh_from_db()
        self.assertEqual(self.portfolio.expires_at, first_expiry)

    def test_fulfill_rejects_amount_mismatch_and_suspended(self) -> None:
        """Reject mismatched amounts and suspended portfolios during fulfillment."""
        with self.assertRaises(PaymentError):
            fulfill_payment_order("order_live_1", "pay_bad", 100)
        self.portfolio.suspend()
        with self.assertRaises(PaymentError):
            fulfill_payment_order("order_live_1", "pay_sus", 900)

    def test_early_renewal_stacks_via_fulfill(self) -> None:
        """Stack 90 days onto existing future expiry when renewing early."""
        fulfill_payment_order("order_live_1", "pay_1", 900)
        self.portfolio.refresh_from_db()
        first = self.portfolio.expires_at
        assert first is not None
        PaymentOrder.objects.create(
            user=self.user, portfolio=self.portfolio, razorpay_order_id="order_renew_2",
            amount_paise=1900, duration_days=90,
        )
        fulfill_payment_order("order_renew_2", "pay_2", 1900)
        self.portfolio.refresh_from_db()
        self.assertEqual(self.portfolio.expires_at, first + timedelta(days=90))

    @override_settings(DEBUG=False, RAZORPAY_KEY_ID="")
    def test_dev_fallback_blocked_when_debug_false(self) -> None:
        """Return 404 for local dev payment endpoint when DEBUG is False."""
        self.client.force_login(self.user)
        res = self.client.post(f"/billing/dev-complete/{self.portfolio.pk}/", {"duration_days": 30})
        self.assertEqual(res.status_code, 404)

    @override_settings(DEBUG=True, RAZORPAY_KEY_ID="rzp_test_present")
    def test_dev_fallback_blocked_when_keys_present(self) -> None:
        """Return 404 for local dev payment endpoint whenever Razorpay keys are set."""
        self.client.force_login(self.user)
        res = self.client.post(f"/billing/dev-complete/{self.portfolio.pk}/", {"duration_days": 30})
        self.assertEqual(res.status_code, 404)
