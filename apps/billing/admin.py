"""Django Admin configuration for billing payment orders and free trial claims."""

from typing import Any

from django.contrib import admin
from django.http import HttpRequest

from apps.billing.models import FreeTrialClaim, PaymentOrder


@admin.register(PaymentOrder)
class PaymentOrderAdmin(admin.ModelAdmin):
    """Strictly read-only admin interface for auditing UPI payment orders."""

    actions = None
    list_display = (
        "razorpay_order_id",
        "portfolio",
        "user",
        "duration_days",
        "amount_inr",
        "is_paid",
        "requires_review",
        "paid_at",
        "created_at",
    )
    list_filter = ("is_paid", "requires_review", "duration_days")
    list_select_related = ("portfolio", "user")
    search_fields = (
        "razorpay_order_id",
        "razorpay_payment_id",
        "portfolio__slug",
        "portfolio_slug_snapshot",
        "user__username",
        "user__email",
    )
    readonly_fields = (
        "user",
        "portfolio",
        "portfolio_slug_snapshot",
        "razorpay_order_id",
        "razorpay_payment_id",
        "amount_paise",
        "amount_inr",
        "duration_days",
        "is_paid",
        "requires_review",
        "created_at",
        "paid_at",
    )

    @admin.display(description="Amount (INR)")
    def amount_inr(self, obj: PaymentOrder) -> str:
        """Display exact rupee amount formatted from integer paise."""
        return f"₹{obj.amount_inr_display}"

    def has_add_permission(self, request: HttpRequest) -> bool:
        """Disallow creating payment records manually."""
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        """Disallow modifying payment records in Django Admin."""
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        """Disallow deleting payment records in Django Admin."""
        return False


@admin.register(FreeTrialClaim)
class FreeTrialClaimAdmin(admin.ModelAdmin):
    """Read-only audit log of claimed one-time free trials."""

    actions = None
    list_display = ("user", "portfolio_slug", "claimed_at", "expires_at")
    list_select_related = ("user",)
    search_fields = ("user__username", "user__email", "portfolio_slug")
    readonly_fields = ("user", "portfolio_slug", "claimed_at", "expires_at")

    def has_add_permission(self, request: HttpRequest) -> bool:
        """Disallow manually inserting trial claim rows."""
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        """Disallow modifying claimed trial records."""
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        """Prevent deleting lifetime trial claims via the admin interface."""
        return False
