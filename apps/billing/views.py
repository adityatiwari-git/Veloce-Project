"""Views for UPI checkout, verification, signed webhooks, and payment receipts."""

import json
import uuid
from typing import Any

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.billing.models import PaymentOrder
from apps.billing.services import (
    PaymentError,
    create_local_dev_order,
    create_razorpay_order,
    fulfill_payment_order,
    get_plan_options,
    verify_razorpay_checkout_signature,
    verify_webhook_signature,
)
from apps.portfolios.builder_views import build_portfolio_live_url
from apps.portfolios.models import Portfolio


def _is_local_dev_fallback() -> bool:
    """Return True only when DEBUG is enabled and Razorpay keys are unset."""
    return bool(settings.DEBUG and not settings.RAZORPAY_KEY_ID)


def _extract_webhook_payment(payload: dict[str, Any]) -> tuple[str, str, int] | None:
    """Extract order ID, payment ID, and amount in paise from a Razorpay webhook."""
    event = payload.get("event", "")
    if event not in {"payment.captured", "order.paid"}:
        return None
    payment_entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
    order_entity = payload.get("payload", {}).get("order", {}).get("entity", {})
    order_id = payment_entity.get("order_id") or order_entity.get("id") or ""
    payment_id = payment_entity.get("id") or ""
    amount = payment_entity.get("amount") or order_entity.get("amount")
    if not order_id or not isinstance(amount, int):
        return None
    return str(order_id), str(payment_id), amount


@login_required
@require_http_methods(["GET", "POST"])
def checkout_view(request: HttpRequest, portfolio_id: int) -> HttpResponse:
    """Render UPI plan selection and optionally initiate a Razorpay order."""
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    if portfolio.status == Portfolio.Status.SUSPENDED:
        ctx = {"portfolio": portfolio, "error": "This portfolio is suspended and cannot be renewed."}
        return render(request, "billing/checkout.html", ctx, status=403)
    order: PaymentOrder | None = None
    error = ""
    if request.method == "POST" and not _is_local_dev_fallback():
        try:
            days = int(request.POST.get("duration_days", 30))
            order = create_razorpay_order(request.user, portfolio, days)
            from apps.portfolios.analytics import record_event
            record_event("checkout_started", user=request.user, portfolio=portfolio, metadata={"duration_days": days})
        except (ValueError, PaymentError) as exc:
            error = str(exc)
    ctx = {
        "portfolio": portfolio, "plans": get_plan_options(), "order": order,
        "error": error, "razorpay_key_id": settings.RAZORPAY_KEY_ID,
        "dev_fallback": _is_local_dev_fallback(),
    }
    return render(request, "billing/checkout.html", ctx)


@login_required
@require_POST
def dev_complete_view(request: HttpRequest, portfolio_id: int) -> HttpResponse:
    """Complete a local-only test payment when DEBUG is True and Razorpay keys are empty."""
    if not _is_local_dev_fallback():
        raise Http404("Local test payments are disabled.")
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    try:
        from apps.portfolios.analytics import record_event

        days = int(request.POST.get("duration_days", 30))
        record_event("checkout_started", user=request.user, portfolio=portfolio, metadata={"duration_days": days, "dev": True})
        order = create_local_dev_order(request.user, portfolio, days)
        order, _ = fulfill_payment_order(
            order.razorpay_order_id, f"dev_pay_{uuid.uuid4().hex[:12]}", order.amount_paise
        )
    except (ValueError, PaymentError) as exc:
        return render(
            request,
            "billing/checkout.html",
            {"portfolio": portfolio, "plans": get_plan_options(), "error": str(exc), "dev_fallback": True},
            status=400,
        )
    return render(
        request,
        "billing/success.html",
        {"order": order, "portfolio": portfolio, "live_url": build_portfolio_live_url(portfolio.slug)},
    )


@login_required
@require_POST
def verify_payment_view(request: HttpRequest) -> HttpResponse:
    """Verify Razorpay checkout signature and activate the portfolio."""
    order_id = request.POST.get("razorpay_order_id", "")
    payment_id = request.POST.get("razorpay_payment_id", "")
    signature = request.POST.get("razorpay_signature", "")
    if not verify_razorpay_checkout_signature(order_id, payment_id, signature):
        return HttpResponse("Invalid payment signature.", status=400)
    order = get_object_or_404(PaymentOrder, razorpay_order_id=order_id, user=request.user)
    try:
        order, _ = fulfill_payment_order(order_id, payment_id, order.amount_paise)
    except PaymentError as exc:
        return HttpResponse(str(exc), status=400)
    portfolio = order.portfolio
    return render(
        request,
        "billing/success.html",
        {"order": order, "portfolio": portfolio, "live_url": build_portfolio_live_url(portfolio.slug)},
    )


@csrf_exempt
@require_POST
def webhook_view(request: HttpRequest) -> JsonResponse:
    """Verify raw Razorpay webhook HMAC and idempotently fulfill captured payments."""
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not verify_webhook_signature(request.body, signature):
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
        _, activated = fulfill_payment_order(order_id, payment_id, amount_paise)
    except PaymentError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    return JsonResponse({"ok": True, "activated": activated})


@login_required
@require_GET
def history_view(request: HttpRequest) -> HttpResponse:
    """Display the signed-in user's payment receipts table."""
    orders = PaymentOrder.objects.filter(user=request.user).select_related("portfolio")
    return render(request, "billing/history.html", {"orders": orders})
