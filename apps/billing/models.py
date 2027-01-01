"""Models for UPI payment orders and one-per-account free trial claims."""

from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


def format_paise_inr(paise: int) -> str:
    """Format an integer paise amount as an exact rupee string without floats."""
    safe = max(0, int(paise))
    rupees, rem = divmod(safe, 100)
    return f"{rupees}" if rem == 0 else f"{rupees}.{rem:02d}"


class PaymentOrder(models.Model):
    """Tracks a Razorpay UPI order for activating or renewing a portfolio."""

    class DurationDays(models.IntegerChoices):
        MONTH = 30, "30 Days"
        TWO_MONTHS = 60, "60 Days"
        QUARTER = 90, "90 Days (Legacy)"
        FOUR_MONTHS = 120, "120 Days"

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
    requires_review = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["razorpay_payment_id"],
                condition=~models.Q(razorpay_payment_id=""),
                name="unique_nonblank_razorpay_payment_id",
            ),
        ]

    def __str__(self) -> str:
        """Return a concise summary of the payment order."""
        state = "PAID" if self.is_paid else "PENDING"
        return f"{self.razorpay_order_id} ({self.duration_days}d - {state})"

    @property
    def amount_inr_display(self) -> str:
        """Return exact rupee formatting using integer arithmetic."""
        return format_paise_inr(self.amount_paise)

    def clean(self) -> None:
        """Validate positive amount, allowed duration, and order identifier."""
        if not (self.razorpay_order_id or "").strip():
            raise ValidationError("razorpay_order_id cannot be blank.")
        if self.amount_paise is None or self.amount_paise <= 0:
            raise ValidationError("amount_paise must be greater than zero.")
        if self.duration_days not in self.DurationDays.values:
            raise ValidationError("duration_days must be 30, 60, 90, or 120.")
        if self.user_id and self.portfolio_id and self.portfolio.owner_id != self.user_id:
            raise ValidationError("The order account must own its portfolio.")

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Auto-populate portfolio_slug_snapshot when saving new orders."""
        if not self.portfolio_slug_snapshot and self.portfolio_id:
            self.portfolio_slug_snapshot = self.portfolio.slug
        super().save(*args, **kwargs)


class FreeTrialClaim(models.Model):
    """Records a one-time free trial claim per user account, surviving deletions."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="free_trial_claim",
    )
    portfolio_slug = models.CharField(max_length=30)
    claimed_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        ordering = ["-claimed_at"]

    def __str__(self) -> str:
        """Return a readable summary of the claimed free trial."""
        return f"trial:{self.user_id}:{self.portfolio_slug}"
