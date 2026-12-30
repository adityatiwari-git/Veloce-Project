"""Django Admin configuration for billing payment orders."""

from django.contrib import admin

from apps.billing.models import PaymentOrder


@admin.register(PaymentOrder)
class PaymentOrderAdmin(admin.ModelAdmin):
    """Read-friendly admin interface for inspecting UPI payment orders."""

    list_display = (
        "razorpay_order_id",
        "portfolio",
        "user",
        "duration_days",
        "amount_paise",
        "is_paid",
        "paid_at",
        "created_at",
    )
    list_filter = ("is_paid", "duration_days")
    search_fields = (
        "razorpay_order_id",
        "razorpay_payment_id",
        "portfolio__slug",
        "user__username",
        "user__email",
    )
    readonly_fields = (
        "razorpay_order_id",
        "razorpay_payment_id",
        "portfolio_slug_snapshot",
        "created_at",
        "paid_at",
    )
