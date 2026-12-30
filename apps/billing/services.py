"""Razorpay UPI order creation, HMAC verification, and idempotent fulfillment."""

import hashlib
import hmac
import uuid
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.billing.models import PaymentOrder
from apps.portfolios.models import Portfolio


class PaymentError(Exception):
    """Plain-English error raised for invalid or refused payment operations."""


def get_plan_amount_paise(duration_days: int) -> int:
    """Return the configured price in paise for a 30-day or 90-day plan."""
    if duration_days == PaymentOrder.DurationDays.MONTH:
        return settings.PLAN_30D_PAISE
    if duration_days == PaymentOrder.DurationDays.QUARTER:
        return settings.PLAN_90D_PAISE
    raise PaymentError("Unsupported plan duration.")


def get_plan_options() -> list[dict[str, Any]]:
    """Return dynamic plan pricing cards calculated from environment settings."""
    p30 = settings.PLAN_30D_PAISE
    p90 = settings.PLAN_90D_PAISE
    savings_paise = max(0, (p30 * 3) - p90)
    return [
        {
            "duration_days": 30,
            "label": "1 month",
            "amount_paise": p30,
            "display_inr": f"{p30 // 100}" if p30 % 100 == 0 else f"{p30 / 100:.2f}",
            "note": "30 days live hosting",
        },
        {
            "duration_days": 90,
            "label": "3 months",
            "amount_paise": p90,
            "display_inr": f"{p90 // 100}" if p90 % 100 == 0 else f"{p90 / 100:.2f}",
            "note": f"90 days live (save ₹{savings_paise // 100 if savings_paise % 100 == 0 else f'{savings_paise / 100:.2f}'})",
        },
    ]


def _get_razorpay_client() -> Any:
    """Create a configured Razorpay SDK client from settings."""
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise PaymentError("Razorpay keys are not configured.")
    import razorpay

    return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def create_razorpay_order(user: Any, portfolio: Portfolio, duration_days: int) -> PaymentOrder:
    """Create a Razorpay INR order and local pending PaymentOrder record."""
    if portfolio.status == Portfolio.Status.SUSPENDED:
        raise PaymentError("Suspended portfolios cannot be activated or renewed.")
    amount_paise = get_plan_amount_paise(duration_days)
    client = _get_razorpay_client()
    remote = client.order.create(
        {
            "amount": amount_paise,
            "currency": "INR",
            "receipt": f"veloce-{portfolio.pk}-{uuid.uuid4().hex[:8]}",
            "notes": {"portfolio_id": str(portfolio.pk), "slug": portfolio.slug},
        }
    )
    return PaymentOrder.objects.create(
        user=user,
        portfolio=portfolio,
        portfolio_slug_snapshot=portfolio.slug,
        razorpay_order_id=remote["id"],
        amount_paise=amount_paise,
        duration_days=duration_days,
    )


def create_local_dev_order(user: Any, portfolio: Portfolio, duration_days: int) -> PaymentOrder:
    """Create a local-only test order when DEBUG is True and Razorpay keys are empty."""
    if not settings.DEBUG or settings.RAZORPAY_KEY_ID:
        raise PaymentError("Local test payments are disabled in this environment.")
    if portfolio.status == Portfolio.Status.SUSPENDED:
        raise PaymentError("Suspended portfolios cannot be activated or renewed.")
    amount_paise = get_plan_amount_paise(duration_days)
    return PaymentOrder.objects.create(
        user=user,
        portfolio=portfolio,
        portfolio_slug_snapshot=portfolio.slug,
        razorpay_order_id=f"dev_order_{uuid.uuid4().hex[:14]}",
        amount_paise=amount_paise,
        duration_days=duration_days,
    )


def verify_razorpay_checkout_signature(order_id: str, payment_id: str, signature: str) -> bool:
    """Verify the Razorpay checkout signature using constant-time HMAC-SHA256."""
    secret = settings.RAZORPAY_KEY_SECRET
    if not secret or not order_id or not payment_id or not signature:
        return False
    payload = f"{order_id}|{payment_id}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def verify_webhook_signature(raw_body: bytes, signature: str) -> bool:
    """Verify X-Razorpay-Signature against raw webhook request bytes."""
    secret = settings.RAZORPAY_WEBHOOK_SECRET
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def fulfill_payment_order(
    razorpay_order_id: str,
    razorpay_payment_id: str,
    amount_paise: int,
) -> tuple[PaymentOrder, bool]:
    """Idempotently mark an order paid and activate its portfolio under row locks."""
    from apps.portfolios.analytics import record_event

    with transaction.atomic():
        try:
            order = PaymentOrder.objects.select_for_update().get(razorpay_order_id=razorpay_order_id)
        except PaymentOrder.DoesNotExist as exc:
            raise PaymentError("Payment order not found.") from exc
        if order.is_paid:
            return order, False
        if amount_paise != order.amount_paise:
            raise PaymentError("Payment amount does not match the order total.")
        portfolio = Portfolio.objects.select_for_update().get(pk=order.portfolio_id)
        if portfolio.status == Portfolio.Status.SUSPENDED:
            raise PaymentError("Cannot activate a suspended portfolio.")
        order.is_paid = True
        order.razorpay_payment_id = razorpay_payment_id
        order.paid_at = timezone.now()
        order.save(update_fields=["is_paid", "razorpay_payment_id", "paid_at"])
        portfolio.activate(order.duration_days)
        meta = {"duration_days": order.duration_days, "amount_paise": order.amount_paise}
        record_event("payment_succeeded", user=order.user, portfolio=portfolio, metadata=meta)
        return order, True
