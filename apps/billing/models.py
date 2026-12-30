"""Models for UPI payment orders."""

from django.conf import settings
from django.db import models


class PaymentOrder(models.Model):
    """Tracks a Razorpay UPI order for activating or renewing a portfolio."""

    class DurationDays(models.IntegerChoices):
        MONTH = 30, "30 Days"
        QUARTER = 90, "90 Days"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="payment_orders",
    )
    portfolio = models.ForeignKey(
        "portfolios.Portfolio",
        on_delete=models.PROTECT,
        related_name="payment_orders",
    )
    portfolio_slug_snapshot = models.CharField(
        max_length=30,
        blank=True,
        default="",
    )
    razorpay_order_id = models.CharField(
        max_length=100,
        unique=True,
        db_index=True,
    )
    razorpay_payment_id = models.CharField(
        max_length=100,
        blank=True,
        default="",
    )
    amount_paise = models.PositiveIntegerField()
    duration_days = models.PositiveSmallIntegerField(
        choices=DurationDays.choices,
    )
    is_paid = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        """Return a concise summary of the payment order."""
        state = "PAID" if self.is_paid else "PENDING"
        return f"{self.razorpay_order_id} ({self.duration_days}d - {state})"
