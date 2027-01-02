"""Views for UPI checkout, verification, signed webhooks, and payment receipts."""

import json
import logging
from typing import Any

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.billing.models import PaymentOrder
from apps.billing.services import (
    PaymentError,
    PaymentPending,
    confirm_checkout_payment,
    create_local_dev_order,
    create_razorpay_order,
    fulfill_payment_order,
    get_plan_options,
    has_used_free_trial,
    local_payments_available,
    payments_available,
    start_free_trial,
    verify_razorpay_checkout_signature,
    verify_webhook_signature,
)
from apps.portfolios.builder_views import build_portfolio_live_url
from apps.portfolios.models import AccountEmail, Portfolio
from apps.portfolios.rate_limit import get_client_key, is_rate_limited, rate_limit_response

logger = logging.getLogger(__name__)


def _is_local_dev_fallback() -> bool:
    """Return True only when DEBUG is enabled and all Razorpay keys are unset."""
    return local_payments_available()


def _extract_webhook_payment(payload: Any) -> tuple[str, str, int] | None:
    """Validate and extract order ID, payment ID, and INR paise from a webhook body."""
    if not isinstance(payload, dict):
        return None
    event = payload.get("event", "")
    if event not in ("payment.captured", "order.paid"):
        return None
    body = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
    pay_wrap = body.get("payment") if isinstance(body.get("payment"), dict) else {}
    ord_wrap = body.get("order") if isinstance(body.get("order"), dict) else {}
    payment = pay_wrap.get("entity") if isinstance(pay_wrap.get("entity"), dict) else {}
    order = ord_wrap.get("entity") if isinstance(ord_wrap.get("entity"), dict) else {}
    if payment.get("currency") != "INR" or payment.get("status") != "captured" or payment.get("captured") is False:
        return None
    order_id, payment_id, amount = payment.get("order_id"), payment.get("id"), payment.get("amount")
    if not all(isinstance(value, str) and 0 < len(value) <= 100 for value in (order_id, payment_id)):
        return None
    if type(amount) is not int or amount <= 0:
        return None
    if order and (order.get("id") != order_id or order.get("currency") != "INR" or order.get("amount") != amount):
        return None
    if event == "order.paid" and order.get("status") != "paid":
        return None
    return order_id, payment_id, amount


@login_required
@require_http_methods(["GET", "POST"])
@never_cache
def checkout_view(request: HttpRequest, portfolio_id: int) -> HttpResponse:
    """Render free trial option (if unused) and 30/60/120-day UPI checkout plans."""
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    if portfolio.status == Portfolio.Status.SUSPENDED:
        ctx = {"portfolio": portfolio, "error": "This portfolio is suspended and cannot be renewed."}
        return render(request, "billing/checkout.html", ctx, status=403)
    order: PaymentOrder | None = None
    error = ""
    if request.method == "POST" and not _is_local_dev_fallback():
        if is_rate_limited("billing-checkout", get_client_key(request), 20, 300):
            return rate_limit_response(retry_after=300)
        try:
            days = int(request.POST.get("duration_days", 30))
            order = create_razorpay_order(request.user, portfolio, days)
            from apps.portfolios.analytics import record_event
            record_event("checkout_started", user=request.user, portfolio=portfolio, metadata={"duration_days": days})
        except (ValueError, PaymentError) as exc:
            error = str(exc)
    trial_used = has_used_free_trial(request.user)
    needs_verified_email = bool(getattr(settings, "ACCOUNT_EMAIL_ENABLED", False) and not AccountEmail.objects.filter(user=request.user, verified_at__isnull=False).exists())
    ctx = {
        "portfolio": portfolio, "plans": get_plan_options(request.user), "order": order,
        "error": error, "razorpay_key_id": settings.RAZORPAY_KEY_ID,
        "dev_fallback": _is_local_dev_fallback(),
        "paid_checkout_available": payments_available() and not needs_verified_email,
        "needs_verified_email": needs_verified_email and payments_available(),
        "trial_used": trial_used,
        "trial_eligible": not getattr(settings, "LAUNCH_PREVIEW", False) and not trial_used and not portfolio.is_live,
    }
    return render(request, "billing/checkout.html", ctx)


@login_required
@require_POST
def start_trial_view(request: HttpRequest, portfolio_id: int) -> HttpResponse:
    """Activate the user's one-time 3-day free trial via PRG redirect."""
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    try:
        claim = start_free_trial(request.user, portfolio)
        display = getattr(settings, "DISPLAY_DOMAIN", settings.BASE_DOMAIN)
        messages.success(
            request,
            f"Free trial started! {portfolio.slug}.{display} is live until {claim.expires_at:%Y-%m-%d %H:%M} UTC.",
        )
        return redirect("preview", portfolio_id=portfolio.pk)
    except PaymentError as exc:
        messages.error(request, str(exc))
        return redirect("billing_checkout", portfolio_id=portfolio.pk)


@login_required
@require_POST
def dev_complete_view(request: HttpRequest, portfolio_id: int) -> HttpResponse:
    """Complete a local-only test payment and redirect to prevent double-submit on refresh."""
    if not _is_local_dev_fallback():
        raise Http404("Local test payments are disabled.")
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    try:
        from apps.portfolios.analytics import record_event

        days = int(request.POST.get("duration_days", 30))
        record_event("checkout_started", user=request.user, portfolio=portfolio, metadata={"duration_days": days, "dev": True})
        order = create_local_dev_order(request.user, portfolio, days)
        order, _ = fulfill_payment_order(
            order.razorpay_order_id, order.razorpay_order_id.replace("dev_order_", "dev_pay_", 1), order.amount_paise
        )
    except (ValueError, PaymentError) as exc:
        return render(
            request,
            "billing/checkout.html",
            {"portfolio": portfolio, "plans": get_plan_options(request.user), "error": str(exc), "dev_fallback": True},
            status=400,
        )
    request.session["last_paid_order_id"] = order.razorpay_order_id
    return redirect("billing_history")


@login_required
@require_POST
@never_cache
def verify_payment_view(request: HttpRequest) -> HttpResponse:
    """Verify Razorpay checkout signature and activate the portfolio."""
    order_id = (request.POST.get("razorpay_order_id") or "").strip()
    payment_id = (request.POST.get("razorpay_payment_id") or "").strip()
    signature = (request.POST.get("razorpay_signature") or "").strip()
    if not verify_razorpay_checkout_signature(order_id, payment_id, signature):
        logger.warning("Checkout HMAC mismatch for user=%s", request.user.pk)
        return HttpResponse("Invalid payment signature.", status=400)
    order = get_object_or_404(PaymentOrder, razorpay_order_id=order_id, user=request.user)
    try:
        order, activated = confirm_checkout_payment(order, payment_id)
    except PaymentPending as exc:
        messages.info(request, str(exc))
        return redirect("billing_history")
    except PaymentError as exc:
        return HttpResponse(str(exc), status=400)
    portfolio = order.portfolio
    if order.requires_review:
        messages.warning(request, "Payment captured, but this portfolio requires support review before activation.")
        return redirect("billing_history")
    if not portfolio.is_live:
        messages.info(request, "Payment is already recorded. Check your portfolio status in the dashboard.")
        return redirect("billing_history")
    return render(
        request,
        "billing/success.html",
        {"order": order, "portfolio": portfolio, "live_url": build_portfolio_live_url(portfolio.slug), "activated": activated},
    )


@csrf_exempt
@require_POST
def webhook_view(request: HttpRequest) -> JsonResponse:
    """Verify raw Razorpay webhook HMAC and idempotently fulfill captured payments."""
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not verify_webhook_signature(request.body, signature):
        logger.warning("Webhook signature verification failed.")
        return JsonResponse({"ok": False, "error": "Invalid signature"}, status=400)
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"ok": False, "error": "Invalid JSON"}, status=400)
    extracted = _extract_webhook_payment(payload)
    if extracted is None:
        return JsonResponse({"ok": True, "ignored": True})
    order_id, payment_id, amount_paise = extracted
    try:
        order, activated = fulfill_payment_order(order_id, payment_id, amount_paise)
    except PaymentError as exc:
        logger.warning("Webhook fulfillment issue: %s", exc)
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    return JsonResponse({"ok": True, "activated": activated, "needs_review": order.requires_review})


@login_required
@require_GET
@never_cache
def history_view(request: HttpRequest) -> HttpResponse:
    """Display the signed-in user's payment receipts table."""
    orders = PaymentOrder.objects.filter(user=request.user).select_related("portfolio")
    last_order_id = request.session.pop("last_paid_order_id", "")
    return render(request, "billing/history.html", {"orders": orders, "last_order_id": last_order_id})
