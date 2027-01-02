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
    PAYMENTS_ENABLED=True,
    RAZORPAY_KEY_ID="rzp_live_123",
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
        mock_cli.return_value.order.create.return_value = {"id": "order_remote_99", "amount": 1900, "currency": "INR"}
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
            "payload": {"payment": {"entity": {"id": "pay_1", "order_id": "order_live_1", "amount": 900, "currency": "INR", "status": "captured"}}},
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

    def test_fulfill_rejects_amount_mismatch_and_records_suspended_capture(self) -> None:
        """Reject mismatched amounts and record captured suspended orders for review."""
        with self.assertRaises(PaymentError):
            fulfill_payment_order("order_live_1", "pay_bad", 100)
        self.portfolio.suspend()
        order, activated = fulfill_payment_order("order_live_1", "pay_sus", 900)
        self.assertFalse(activated)
        self.assertTrue(order.is_paid)
        self.assertTrue(order.requires_review)
        self.portfolio.refresh_from_db()
        self.assertFalse(self.portfolio.is_live)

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

    def test_non_ascii_signature_and_bad_currency_handled_safely(self) -> None:
        """Reject non-ASCII signatures without 500 and ignore non-INR webhooks."""
        from apps.billing.models import format_paise_inr

        body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {"id": "p", "order_id": "order_live_1", "amount": 900, "currency": "USD", "status": "captured"}}}}).encode("utf-8")
        non_ascii = self.client.post("/billing/webhook/", body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE="ééé")
        self.assertEqual(non_ascii.status_code, 400)
        sig = self._sign_webhook(body)
        ignored = self.client.post("/billing/webhook/", body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE=sig)
        self.assertEqual(ignored.status_code, 200)
        self.assertTrue(ignored.json().get("ignored"))
        self.assertEqual(format_paise_inr(950), "9.50")
        self.assertEqual(format_paise_inr(900), "9")

    @override_settings(PLAN_TRIAL_DAYS=3, PLAN_30D_PAISE=4900, PLAN_60D_PAISE=8900, PLAN_120D_PAISE=14900)
    def test_free_trial_once_per_account_and_plan_options(self) -> None:
        """Allow a single 3-day free trial per account even if the portfolio is deleted."""
        from apps.billing.models import FreeTrialClaim
        from apps.billing.services import get_plan_options

        plans = get_plan_options()
        self.assertEqual([(p["duration_days"], p["display_inr"]) for p in plans], [(30, "49"), (60, "89"), (120, "149")])
        self.assertEqual(plans[1]["savings_inr"], "9")
        self.assertEqual(plans[2]["savings_inr"], "47")
        self.client.force_login(self.user)
        first = self.client.post(f"/billing/trial/{self.portfolio.pk}/")
        self.assertEqual(first.status_code, 302)
        self.portfolio.refresh_from_db()
        self.assertTrue(self.portfolio.is_live)
        self.assertTrue(FreeTrialClaim.objects.filter(user=self.user).exists())
        second_site = Portfolio.objects.create(owner=self.user, slug="second-try")
        self.client.post(f"/billing/trial/{second_site.pk}/")
        second_site.refresh_from_db()
        self.assertFalse(second_site.is_live)

    @override_settings(PLAN_30D_INTRO_PAISE=900, PLAN_30D_PAISE=4900, PLAN_60D_PAISE=8900, PLAN_120D_PAISE=14900)
    def test_first_time_intro_30d_offer_switches_to_regular_after_payment(self) -> None:
        """Charge ₹9 on the first 30d purchase and regular ₹49 on every order after."""
        from apps.billing.services import get_plan_amount_paise, get_plan_options

        first_plans = get_plan_options(self.user)
        self.assertEqual((first_plans[0]["display_inr"], first_plans[0]["original_inr"]), ("9", "49"))
        self.assertTrue(first_plans[0]["is_intro"])
        self.assertEqual(get_plan_amount_paise(30, user=self.user), 900)
        self.assertEqual(get_plan_amount_paise(60, user=self.user), 8900)
        # Complete first payment
        fulfill_payment_order("order_live_1", "pay_intro_1", 900)
        later_plans = get_plan_options(self.user)
        self.assertEqual((later_plans[0]["display_inr"], later_plans[0]["original_inr"]), ("49", ""))
        self.assertFalse(later_plans[0]["is_intro"])
        self.assertEqual(get_plan_amount_paise(30, user=self.user), 4900)

    @override_settings(PLAN_30D_INTRO_PAISE=900, PLAN_30D_PAISE=4900)
    def test_pending_intro_order_reused_or_blocked_across_portfolios(self) -> None:
        """Prevent multi-tab duplicate pending ₹9 orders across different portfolios."""
        from apps.billing.services import _check_pending_intro_order

        self.assertEqual(_check_pending_intro_order(self.user, self.portfolio, 900), self.order)
        other_site = Portfolio.objects.create(owner=self.user, slug="other-intro")
        with self.assertRaises(PaymentError):
            _check_pending_intro_order(self.user, other_site, 900)

    @override_settings(PAYMENTS_ENABLED=False)
    @patch("apps.billing.services._get_razorpay_client")
    def test_disabled_checkout_never_creates_provider_order(self, mock_cli: MagicMock) -> None:
        """No new orders are created before an explicit payment launch opt-in."""
        with self.assertRaises(PaymentError):
            create_razorpay_order(self.user, self.portfolio, 60)
        mock_cli.assert_not_called()
        self.client.force_login(self.user)
        response = self.client.get(f"/billing/checkout/{self.portfolio.pk}/")
        self.assertContains(response, "Paid checkout unavailable")

    @override_settings(DEBUG=False, RAZORPAY_KEY_ID="rzp_test_123")
    def test_test_keys_cannot_enable_live_checkout(self) -> None:
        """Reject accidental sandbox credentials in production."""
        from apps.billing.services import payments_available

        self.assertFalse(payments_available())

    @patch("apps.billing.services._get_razorpay_client")
    def test_checkout_signature_alone_does_not_activate(self, mock_cli: MagicMock) -> None:
        """A correctly signed authorized but uncaptured payment is not a sale."""
        mock_cli.return_value.payment.fetch.return_value = {"id": "pay_pending", "order_id": "order_live_1", "amount": 900, "currency": "INR", "status": "authorized"}
        signature = hmac.new(b"rzp_secret_123", b"order_live_1|pay_pending", hashlib.sha256).hexdigest()
        self.client.force_login(self.user)
        data = {"razorpay_order_id": "order_live_1", "razorpay_payment_id": "pay_pending", "razorpay_signature": signature}
        self.assertEqual(self.client.post("/billing/verify/", data).status_code, 302)
        self.order.refresh_from_db()
        self.assertFalse(self.order.is_paid)
        self.portfolio.refresh_from_db()
        self.assertFalse(self.portfolio.is_live)
        mock_cli.return_value.payment.fetch.return_value["status"] = "captured"
        self.assertEqual(self.client.post("/billing/verify/", data).status_code, 200)
        self.order.refresh_from_db()
        self.assertTrue(self.order.is_paid)

    @patch("apps.billing.services._get_razorpay_client")
    def test_checkout_rejects_mismatched_provider_payment_details(self, mock_cli: MagicMock) -> None:
        """Reject a captured payment whose provider-reported fields do not match."""
        from apps.billing.services import confirm_checkout_payment

        mock_cli.return_value.payment.fetch.return_value = {"id": "pay_bad", "order_id": "order_wrong", "amount": 900, "currency": "INR", "status": "captured"}
        with self.assertRaises(PaymentError):
            confirm_checkout_payment(self.order, "pay_bad")
        self.order.refresh_from_db()
        self.assertFalse(self.order.is_paid)

    def test_payment_id_cannot_fulfill_another_order(self) -> None:
        """One captured payment may grant only one order's entitlement."""
        fulfill_payment_order("order_live_1", "pay_once", 900)
        second = PaymentOrder.objects.create(user=self.user, portfolio=self.portfolio, razorpay_order_id="order_other", amount_paise=900, duration_days=30)
        with self.assertRaises(PaymentError):
            fulfill_payment_order("order_other", "pay_once", 900)
        second.refresh_from_db()
        self.assertFalse(second.is_paid)
        with self.assertRaises(PaymentError):
            fulfill_payment_order("order_live_1", "pay_wrong", 900)

    def test_malformed_webhook_does_not_activate(self) -> None:
        """Signed but incomplete capture payloads must not create entitlements."""
        body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {"id": "", "order_id": "order_live_1", "amount": 900, "currency": ["INR"]}}}}).encode()
        response = self.client.post("/billing/webhook/", body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE=self._sign_webhook(body))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ignored"])
        self.order.refresh_from_db()
        self.assertFalse(self.order.is_paid)
