"""Razorpay UPI orders, HMAC checks, idempotent fulfillment, and free trial logic."""

from datetime import timedelta
import hashlib
import hmac
import logging
import uuid
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.billing.models import FreeTrialClaim, PaymentOrder, format_paise_inr
from apps.portfolios.models import Portfolio

logger = logging.getLogger(__name__)


class PaymentError(Exception):
    """Plain-English error raised for invalid or refused payment/trial operations."""


def is_eligible_for_intro_30d(user: Any) -> bool:
    """Return True when a signed-in user has never completed a paid order yet."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    return not has_paid_order(user) and settings.PLAN_30D_INTRO_PAISE < settings.PLAN_30D_PAISE


def get_plan_amount_paise(duration_days: int, user: Any = None) -> int:
    """Return configured paise price, applying ₹9 intro once on first 30d purchase."""
    if duration_days == PaymentOrder.DurationDays.MONTH:
        if user is not None and is_eligible_for_intro_30d(user):
            return settings.PLAN_30D_INTRO_PAISE
        return settings.PLAN_30D_PAISE
    mapping = {
        PaymentOrder.DurationDays.TWO_MONTHS: settings.PLAN_60D_PAISE,
        PaymentOrder.DurationDays.QUARTER: settings.PLAN_90D_PAISE,
        PaymentOrder.DurationDays.FOUR_MONTHS: settings.PLAN_120D_PAISE,
    }
    if duration_days in mapping:
        return mapping[duration_days]
    raise PaymentError("Unsupported plan duration.")


def _plan_card(
    days: int,
    name: str,
    paise: int,
    p30_regular: int,
    badge: str,
    note: str,
    original_paise: int = 0,
) -> dict[str, Any]:
    """Build one normalized paid plan dictionary using integer savings arithmetic."""
    months = max(1, days // 30)
    is_intro = original_paise > paise
    savings_paise = (p30_regular * months) - paise if not is_intro else 0
    return {
        "duration_days": days,
        "name": name,
        "label": f"{days} days",
        "amount_paise": paise,
        "display_inr": format_paise_inr(paise),
        "original_inr": format_paise_inr(original_paise) if is_intro else "",
        "is_intro": is_intro,
        "monthly_inr": format_paise_inr(round(paise / months)),
        "savings_inr": format_paise_inr(savings_paise) if savings_paise > 0 else "",
        "badge": badge,
        "note": note,
    }


def get_plan_options(user: Any = None) -> list[dict[str, Any]]:
    """Return 30/60/120 day plans, showing the one-time 30d intro price if eligible."""
    p30 = settings.PLAN_30D_PAISE
    p60 = settings.PLAN_60D_PAISE
    p120 = settings.PLAN_120D_PAISE
    intro_ok = user is not None and is_eligible_for_intro_30d(user)
    starter_paise = settings.PLAN_30D_INTRO_PAISE if intro_ok else p30
    starter_badge = "First-time offer" if intro_ok else ""
    starter_note = (
        f"One-time intro price, then ₹{format_paise_inr(p30)}/30 days"
        if intro_ok
        else "Ideal for one interview sprint"
    )
    return [
        _plan_card(30, "Starter", starter_paise, p30, starter_badge, starter_note, original_paise=p30 if intro_ok else 0),
        _plan_card(60, "Growth", p60, p30, "Most popular", "Covers an internship hiring cycle"),
        _plan_card(120, "Season Pass", p120, p30, "Best value", "Full placement season coverage"),
    ]


def has_used_free_trial(user: Any) -> bool:
    """Return True when the account has already claimed its one-time free trial."""
    return bool(user and getattr(user, "is_authenticated", False) and FreeTrialClaim.objects.filter(user=user).exists())


def has_paid_order(user: Any) -> bool:
    """Return True when the account has completed at least one paid order."""
    return bool(user and getattr(user, "is_authenticated", False) and PaymentOrder.objects.filter(user=user, is_paid=True).exists())


def can_create_portfolio(user: Any) -> bool:
    """Allow one portfolio build on the free tier, unlimited after first paid plan."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_staff", False) or has_paid_order(user):
        return True
    return Portfolio.objects.filter(owner=user).count() < 1 and not has_used_free_trial(user)


def start_free_trial(user: Any, portfolio: Portfolio) -> FreeTrialClaim:
    """Atomically claim the account's one-time free trial and activate for 3 days."""
    from apps.portfolios.analytics import record_event

    trial_days = settings.PLAN_TRIAL_DAYS
    now = timezone.now()
    with transaction.atomic():
        locked = Portfolio.objects.select_for_update().get(pk=portfolio.pk, owner=user)
        if locked.status == Portfolio.Status.SUSPENDED:
            raise PaymentError("Suspended portfolios cannot start a free trial.")
        if locked.is_live:
            raise PaymentError("This portfolio is already live.")
        if FreeTrialClaim.objects.filter(user=user).exists():
            raise PaymentError("Your free trial has already been used. Choose a paid plan to go live.")
        try:
            claim = FreeTrialClaim.objects.create(
                user=user,
                portfolio_slug=locked.slug,
                expires_at=now + timedelta(days=trial_days),
            )
        except IntegrityError as exc:
            raise PaymentError("Your free trial has already been used. Choose a paid plan to go live.") from exc
        locked.activate(trial_days)
        meta = {"trial_days": trial_days, "slug": locked.slug}
        transaction.on_commit(lambda: record_event("trial_started", user=user, portfolio=locked, metadata=meta))
        return claim


def _get_razorpay_client() -> Any:
    """Create a configured Razorpay SDK client from settings."""
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise PaymentError("Razorpay keys are not configured.")
    import razorpay

    return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def _check_pending_intro_order(user: Any, portfolio: Portfolio, amount_paise: int) -> PaymentOrder | None:
    """Reuse a pending intro order for the same portfolio or block cross-portfolio duplicates."""
    if amount_paise != settings.PLAN_30D_INTRO_PAISE:
        return None
    pending = PaymentOrder.objects.filter(
        user=user, is_paid=False, duration_days=PaymentOrder.DurationDays.MONTH, amount_paise=amount_paise
    ).first()
    if pending is None:
        return None
    if pending.portfolio_id != portfolio.pk:
        raise PaymentError("Complete or finish your existing first-time ₹9 order before starting another.")
    return pending


def create_razorpay_order(user: Any, portfolio: Portfolio, duration_days: int) -> PaymentOrder:
    """Create a Razorpay INR order using server-verified regular or intro pricing."""
    if portfolio.status == Portfolio.Status.SUSPENDED:
        raise PaymentError("Suspended portfolios cannot be activated or renewed.")
    amount_paise = get_plan_amount_paise(duration_days, user=user)
    existing = _check_pending_intro_order(user, portfolio, amount_paise)
    if existing is not None:
        return existing
    client = _get_razorpay_client()
    remote = client.order.create(
        {
            "amount": amount_paise,
            "currency": "INR",
            "receipt": f"veloce-{portfolio.pk}-{uuid.uuid4().hex[:8]}",
            "notes": {"portfolio_id": str(portfolio.pk), "slug": portfolio.slug},
        }
    )
    order_id = str(remote.get("id") or "").strip()
    if not order_id:
        raise PaymentError("Could not initialize payment order. Please try again.")
    return PaymentOrder.objects.create(
        user=user,
        portfolio=portfolio,
        portfolio_slug_snapshot=portfolio.slug,
        razorpay_order_id=order_id,
        amount_paise=amount_paise,
        duration_days=duration_days,
    )


def create_local_dev_order(user: Any, portfolio: Portfolio, duration_days: int) -> PaymentOrder:
    """Create a local-only test order when DEBUG is True and Razorpay keys are empty."""
    if not (settings.DEBUG and not settings.RAZORPAY_KEY_ID and not settings.RAZORPAY_KEY_SECRET):
        raise PaymentError("Local test payments are disabled in this environment.")
    if portfolio.status == Portfolio.Status.SUSPENDED:
        raise PaymentError("Suspended portfolios cannot be activated or renewed.")
    amount_paise = get_plan_amount_paise(duration_days, user=user)
    existing = _check_pending_intro_order(user, portfolio, amount_paise)
    if existing is not None:
        return existing
    return PaymentOrder.objects.create(
        user=user,
        portfolio=portfolio,
        portfolio_slug_snapshot=portfolio.slug,
        razorpay_order_id=f"dev_order_{uuid.uuid4().hex[:14]}",
        amount_paise=amount_paise,
        duration_days=duration_days,
    )


def verify_razorpay_checkout_signature(order_id: str, payment_id: str, signature: str) -> bool:
    """Verify the Razorpay checkout signature safely using constant-time byte compare."""
    secret = settings.RAZORPAY_KEY_SECRET
    if not secret or not order_id or not payment_id or not signature:
        return False
    payload = f"{order_id}|{payment_id}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest().encode("ascii")
    return hmac.compare_digest(expected, signature.strip().encode("utf-8"))


def verify_webhook_signature(raw_body: bytes, signature: str) -> bool:
    """Verify X-Razorpay-Signature against raw webhook bytes without non-ASCII crashes."""
    secret = settings.RAZORPAY_WEBHOOK_SECRET
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest().encode("ascii")
    return hmac.compare_digest(expected, signature.strip().encode("utf-8"))


def fulfill_payment_order(
    razorpay_order_id: str,
    razorpay_payment_id: str,
    amount_paise: int,
) -> tuple[PaymentOrder, bool]:
    """Idempotently mark an order paid and activate its portfolio under row locks."""
    from apps.portfolios.analytics import record_event

    with transaction.atomic():
        order = PaymentOrder.objects.select_for_update().filter(razorpay_order_id=razorpay_order_id).first()
        if order is None:
            logger.warning("Fulfillment attempted for unknown order %s", razorpay_order_id)
            raise PaymentError("Payment order not found.")
        if order.is_paid:
            return order, False
        if isinstance(amount_paise, bool) or amount_paise != order.amount_paise:
            logger.warning("Amount mismatch for order %s: got %r expected %d", razorpay_order_id, amount_paise, order.amount_paise)
            raise PaymentError("Payment amount does not match the order total.")
        portfolio = Portfolio.objects.select_for_update().get(pk=order.portfolio_id)
        if portfolio.status == Portfolio.Status.SUSPENDED:
            logger.warning("Refused activation for suspended portfolio %s (order=%s)", portfolio.slug, razorpay_order_id)
            raise PaymentError("Cannot activate a suspended portfolio.")
        order.is_paid, order.razorpay_payment_id, order.paid_at = True, razorpay_payment_id, timezone.now()
        order.save(update_fields=["is_paid", "razorpay_payment_id", "paid_at"])
        portfolio.activate(order.duration_days)
        meta = {"duration_days": order.duration_days, "amount_paise": order.amount_paise}
        transaction.on_commit(lambda: record_event("payment_succeeded", user=order.user, portfolio=portfolio, metadata=meta))
        return order, True
