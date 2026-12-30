"""Unit tests for PaymentOrder defaults, amounts, and constraints."""

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.billing.models import PaymentOrder
from apps.portfolios.models import Portfolio

User = get_user_model()


class PaymentOrderTests(TestCase):
    """Tests covering PaymentOrder creation, paise amounts, and uniqueness."""

    def setUp(self) -> None:
        """Create a test user and portfolio for payment order checks."""
        self.user = User.objects.create_user(
            username="carol",
            password="test-password-123",
        )
        self.portfolio = Portfolio.objects.create(
            owner=self.user,
            slug="carol-dev",
        )

    def test_create_30_day_order_defaults(self) -> None:
        """Store 30-day order amount in paise with default unpaid state."""
        order = PaymentOrder.objects.create(
            user=self.user,
            portfolio=self.portfolio,
            razorpay_order_id="order_30d_001",
            amount_paise=900,
            duration_days=PaymentOrder.DurationDays.MONTH,
        )
        self.assertEqual(order.amount_paise, 900)
        self.assertEqual(order.duration_days, 30)
        self.assertFalse(order.is_paid)
        self.assertIsNone(order.paid_at)
        self.assertEqual(order.razorpay_payment_id, "")

    def test_create_90_day_order_stores_paise(self) -> None:
        """Store 90-day order amount in paise with default unpaid state."""
        order = PaymentOrder.objects.create(
            user=self.user,
            portfolio=self.portfolio,
            razorpay_order_id="order_90d_001",
            amount_paise=1900,
            duration_days=PaymentOrder.DurationDays.QUARTER,
        )
        self.assertEqual(order.amount_paise, 1900)
        self.assertEqual(order.duration_days, 90)
        self.assertFalse(order.is_paid)

    def test_duplicate_razorpay_order_id_raises_integrity_error(self) -> None:
        """Enforce database uniqueness on razorpay_order_id."""
        PaymentOrder.objects.create(
            user=self.user,
            portfolio=self.portfolio,
            razorpay_order_id="order_dup_001",
            amount_paise=900,
            duration_days=PaymentOrder.DurationDays.MONTH,
        )
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                PaymentOrder.objects.create(
                    user=self.user,
                    portfolio=self.portfolio,
                    razorpay_order_id="order_dup_001",
                    amount_paise=900,
                    duration_days=PaymentOrder.DurationDays.MONTH,
                )

    def test_razorpay_order_id_field_is_unique_and_indexed(self) -> None:
        """Confirm razorpay_order_id keeps unique and db_index enabled."""
        field = PaymentOrder._meta.get_field("razorpay_order_id")
        self.assertTrue(field.unique)
        self.assertTrue(field.db_index)

    def test_str_reflects_payment_state(self) -> None:
        """Display PENDING or PAID status in PaymentOrder string output."""
        order = PaymentOrder.objects.create(
            user=self.user,
            portfolio=self.portfolio,
            razorpay_order_id="order_str_001",
            amount_paise=900,
            duration_days=PaymentOrder.DurationDays.MONTH,
        )
        self.assertIn("PENDING", str(order))
        order.is_paid = True
        self.assertIn("PAID", str(order))
