"""Razorpay UPI orders, HMAC checks, idempotent fulfillment, and free trial logic."""

import hashlib
import hmac
import logging
import re
import uuid
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.billing.models import FreeTrialClaim, PaymentOrder, format_paise_inr
from apps.portfolios.models import AccountEmail, Portfolio

logger = logging.getLogger(__name__)


class PaymentError(Exception):
    """Plain-English error raised for invalid or refused payment/trial operations."""


class PaymentPending(PaymentError):
    """A signed checkout is awaiting capture and must not grant hosting yet."""


def payments_available() -> bool:
    """Expose paid checkout only after explicit opt-in and complete credentials."""
    return bool(
        getattr(settings, "PAYMENTS_ENABLED", False)
        and not getattr(settings, "LAUNCH_PREVIEW", False)
        and settings.RAZORPAY_KEY_ID
        and settings.RAZORPAY_KEY_SECRET
        and settings.RAZORPAY_WEBHOOK_SECRET
        and (settings.DEBUG or settings.RAZORPAY_KEY_ID.startswith("rzp_live_"))
    )


def local_payments_available() -> bool:
    """Prevent development payment simulation whenever real credentials exist."""
    return bool(
        settings.DEBUG
        and getattr(settings, "ALLOW_LOCAL_DEV_PAYMENTS", False)
        and not settings.RAZORPAY_KEY_ID
        and not settings.RAZORPAY_KEY_SECRET
        and not settings.RAZORPAY_WEBHOOK_SECRET
    )


def _lock_user_portfolio(user: Any, portfolio: Portfolio) -> Portfolio:
    """Serialize account pricing and lock a persisted portfolio owned by the caller."""
    if not getattr(user, "is_authenticated", False) or user.pk is None:
        raise PaymentError("Sign in before using billing.")
    account = get_user_model().objects.select_for_update().only("pk").filter(pk=user.pk).first()
    if account is None:
        raise PaymentError("Account not found.")
    locked = Portfolio.objects.select_for_update().filter(pk=portfolio.pk, owner=user).first()
    if locked is None:
        raise PaymentError("Portfolio not found for this account.")
    if locked.status == Portfolio.Status.SUSPENDED:
        raise PaymentError("Suspended portfolios cannot be activated or renewed.")
    return locked


def is_eligible_for_intro_30d(user: Any) -> bool:
    """Return True when a signed-in user has never completed a paid order yet."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    return not has_paid_order(user) and settings.PLAN_30D_INTRO_PAISE < settings.PLAN_30D_PAISE


def get_plan_amount_paise(duration_days: int, user: Any = None) -> int:
    """Return configured paise price, applying ₹9 intro once on first 30d purchase."""
    if isinstance(duration_days, bool) or not isinstance(duration_days, int):
        raise PaymentError("Unsupported plan duration.")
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
    return not Portfolio.objects.filter(owner=user).exists()


def start_free_trial(user: Any, portfolio: Portfolio) -> FreeTrialClaim:
    """Atomically claim the account's one-time free trial and activate for 3 days."""
    from apps.portfolios.analytics import record_event

    if getattr(settings, "LAUNCH_PREVIEW", False):
        raise PaymentError("Public portfolio hosting is not enabled in this preview.")
    trial_days = settings.PLAN_TRIAL_DAYS
    with transaction.atomic():
        locked = _lock_user_portfolio(user, portfolio)
        if locked.is_live:
            raise PaymentError("This portfolio is already live.")
        if FreeTrialClaim.objects.filter(user=user).exists():
            raise PaymentError("Your free trial has already been used. Choose a paid plan to go live.")
        try:
            with transaction.atomic():
                locked.activate(trial_days)
                claim = FreeTrialClaim.objects.create(
                    user=user,
                    portfolio_slug=locked.slug,
                    expires_at=locked.expires_at,
                )
        except IntegrityError as exc:
            raise PaymentError("Your free trial has already been used. Choose a paid plan to go live.") from exc
        meta = {"trial_days": trial_days, "slug": locked.slug}
        transaction.on_commit(lambda: record_event("trial_started", user=user, portfolio=locked, metadata=meta))
        return claim


def _get_razorpay_client() -> Any:
    """Create a configured Razorpay SDK client from settings."""
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        raise PaymentError("Razorpay keys are not configured.")
    import razorpay
    import requests

    class TimedSession(requests.Session):
        """Bound provider requests, including order creation inside account locks."""

        def request(self, *args: Any, **kwargs: Any) -> Any:
            kwargs["timeout"] = (5, 15)
            return super().request(*args, **kwargs)

    return razorpay.Client(session=TimedSession(), auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def _check_pending_intro_order(user: Any, portfolio: Portfolio, amount_paise: int) -> PaymentOrder | None:
    """Reuse a pending intro order for the same portfolio or block cross-portfolio duplicates."""
    if not is_eligible_for_intro_30d(user) or amount_paise != settings.PLAN_30D_INTRO_PAISE:
        return None
    pending = PaymentOrder.objects.filter(
        user=user, is_paid=False, duration_days=PaymentOrder.DurationDays.MONTH, amount_paise=amount_paise
    ).first()
    if pending is None:
        return None
    if pending.portfolio_id != portfolio.pk:
        raise PaymentError("Complete your existing introductory order before starting another.")
    return pending


def _pending_order(user: Any, portfolio: Portfolio, days: int, amount_paise: int, *, dev: bool) -> PaymentOrder | None:
    """Reuse unpaid matching orders to avoid duplicate purchases on checkout refresh."""
    if days == PaymentOrder.DurationDays.MONTH:
        intro = _check_pending_intro_order(user, portfolio, amount_paise)
        if intro is not None:
            if intro.razorpay_order_id.startswith("dev_order_") != dev:
                raise PaymentError("An incompatible pending order requires support review.")
            return intro
    pending = PaymentOrder.objects.filter(
        user=user, portfolio=portfolio, duration_days=days, amount_paise=amount_paise, is_paid=False,
    )
    dev_pending = pending.filter(razorpay_order_id__startswith="dev_order_")
    return (dev_pending if dev else pending.exclude(razorpay_order_id__startswith="dev_order_")).first()


def _valid_provider_id(value: Any) -> bool:
    """Accept only non-empty provider identifiers within the persisted field size."""
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value) is not None


def _create_provider_order(portfolio: Portfolio, amount_paise: int) -> str:
    """Create and validate a provider order without surfacing gateway exceptions."""
    try:
        remote = _get_razorpay_client().order.create({
            "amount": amount_paise, "currency": "INR", "partial_payment": False,
            "receipt": f"veloce-{portfolio.pk}-{uuid.uuid4().hex[:8]}",
            "notes": {"portfolio_id": str(portfolio.pk), "slug": portfolio.slug},
        })
    except Exception as exc:
        logger.warning("Razorpay order creation failed (%s)", type(exc).__name__)
        raise PaymentError("Payment provider is temporarily unavailable. Please try again.") from exc
    if (
        not isinstance(remote, dict) or not _valid_provider_id(remote.get("id"))
        or remote.get("currency") != "INR" or type(remote.get("amount")) is not int
        or remote.get("amount") != amount_paise
    ):
        raise PaymentError("Could not initialize a valid payment order. Please try again.")
    return remote["id"]


def _store_payment_order(user: Any, portfolio: Portfolio, days: int, amount: int, order_id: str) -> PaymentOrder:
    """Persist immutable pricing and ownership for one provider order."""
    return PaymentOrder.objects.create(
        user=user, portfolio=portfolio, portfolio_slug_snapshot=portfolio.slug,
        razorpay_order_id=order_id, amount_paise=amount, duration_days=days,
    )


def create_razorpay_order(user: Any, portfolio: Portfolio, duration_days: int) -> PaymentOrder:
    """Serialize first-time pricing and create or reuse a server-priced INR order."""
    if not payments_available():
        raise PaymentError("Paid checkout is temporarily unavailable.")
    with transaction.atomic():
        locked = _lock_user_portfolio(user, portfolio)
        if getattr(settings, "ACCOUNT_EMAIL_ENABLED", False) and not AccountEmail.objects.filter(user=user, verified_at__isnull=False).exists():
            raise PaymentError("Verify your recovery email before buying a hosting pass.")
        amount_paise = get_plan_amount_paise(duration_days, user=user)
        existing = _pending_order(user, locked, duration_days, amount_paise, dev=False)
        if existing is not None:
            return existing
        return _store_payment_order(user, locked, duration_days, amount_paise, _create_provider_order(locked, amount_paise))


def create_local_dev_order(user: Any, portfolio: Portfolio, duration_days: int) -> PaymentOrder:
    """Create a local-only test order when DEBUG is True and Razorpay keys are empty."""
    if not local_payments_available():
        raise PaymentError("Local test payments are disabled in this environment.")
    with transaction.atomic():
        locked = _lock_user_portfolio(user, portfolio)
        amount_paise = get_plan_amount_paise(duration_days, user=user)
        existing = _pending_order(user, locked, duration_days, amount_paise, dev=True)
        if existing is not None:
            return existing
        return _store_payment_order(user, locked, duration_days, amount_paise, f"dev_order_{uuid.uuid4().hex[:14]}")


def verify_razorpay_checkout_signature(order_id: str, payment_id: str, signature: str) -> bool:
    """Verify the Razorpay checkout signature safely using constant-time byte compare."""
    secret = settings.RAZORPAY_KEY_SECRET
    if not secret or not _valid_provider_id(order_id) or not _valid_provider_id(payment_id) or not signature:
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


def confirm_checkout_payment(order: PaymentOrder, payment_id: str) -> tuple[PaymentOrder, bool]:
    """Verify the actual Razorpay capture before enabling paid hosting."""
    if not _valid_provider_id(payment_id):
        raise PaymentError("Invalid payment identifier.")
    if order.is_paid:
        return fulfill_payment_order(order.razorpay_order_id, payment_id, order.amount_paise)
    try:
        payment = _get_razorpay_client().payment.fetch(payment_id)
    except Exception as exc:
        logger.warning("Razorpay confirmation unavailable (%s)", type(exc).__name__)
        raise PaymentPending("Payment confirmation is temporarily unavailable. Check your receipts shortly.") from exc
    if (
        not isinstance(payment, dict) or payment.get("id") != payment_id
        or payment.get("order_id") != order.razorpay_order_id
        or payment.get("currency") != "INR" or type(payment.get("amount")) is not int
        or payment.get("amount") != order.amount_paise
    ):
        raise PaymentError("Payment details do not match this order.")
    if payment.get("status") in ("authorized", "created"):
        raise PaymentPending("Payment is awaiting capture. Your portfolio will update once confirmed.")
    if payment.get("status") != "captured" or payment.get("captured") is False:
        raise PaymentError("Payment has not been captured. Please check your receipts.")
    return fulfill_payment_order(order.razorpay_order_id, payment_id, payment["amount"])


def _record_captured_order(order: PaymentOrder, payment_id: str, review: bool) -> None:
    """Store captured payment evidence once, including payments needing review."""
    order.is_paid = True
    order.requires_review = review
    order.razorpay_payment_id = payment_id
    order.paid_at = timezone.now()
    try:
        with transaction.atomic():
            order.save(update_fields=["is_paid", "requires_review", "razorpay_payment_id", "paid_at"])
    except IntegrityError as exc:
        raise PaymentError("Payment identifier has already been recorded.") from exc


def _locked_payment_order(order_id: str) -> PaymentOrder:
    """Lock account then order to keep fulfillment and creation safely serialized."""
    reference = PaymentOrder.objects.filter(razorpay_order_id=order_id).values("user_id").first()
    if reference is None:
        raise PaymentError("Payment order not found.")
    account = get_user_model().objects.select_for_update().only("pk").filter(pk=reference["user_id"]).first()
    order = PaymentOrder.objects.select_for_update().filter(razorpay_order_id=order_id).first()
    if account is None or order is None:
        raise PaymentError("Payment order not found.")
    return order


def fulfill_payment_order(
    razorpay_order_id: str,
    razorpay_payment_id: str,
    amount_paise: int,
) -> tuple[PaymentOrder, bool]:
    """Record captured payments once and activate eligible portfolios under row locks."""
    from apps.portfolios.analytics import record_event

    if not _valid_provider_id(razorpay_order_id) or not _valid_provider_id(razorpay_payment_id):
        raise PaymentError("Invalid payment identifier.")
    with transaction.atomic():
        order = _locked_payment_order(razorpay_order_id)
        if type(amount_paise) is not int or amount_paise <= 0 or amount_paise != order.amount_paise:
            raise PaymentError("Payment amount does not match the order total.")
        if order.is_paid:
            if order.razorpay_payment_id != razorpay_payment_id:
                raise PaymentError("Payment identifier does not match the recorded payment.")
            return order, False
        portfolio = Portfolio.objects.select_for_update().get(pk=order.portfolio_id)
        review = portfolio.status == Portfolio.Status.SUSPENDED or portfolio.owner_id != order.user_id
        _record_captured_order(order, razorpay_payment_id, review)
        if review:
            logger.error("Captured payment requires manual review (order PK %s)", order.pk)
            return order, False
        portfolio.activate(order.duration_days)
        meta = {"duration_days": order.duration_days, "amount_paise": order.amount_paise}
        transaction.on_commit(lambda: record_event("payment_succeeded", user=order.user, portfolio=portfolio, metadata=meta))
        return order, True
