"""Models and slug rules for user portfolios."""

from collections.abc import Collection
from datetime import timedelta, timezone as datetime_timezone
import re
import uuid
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

RESERVED_SLUGS: frozenset[str] = frozenset(
    {
        "www",
        "admin",
        "api",
        "app",
        "pay",
        "preview",
        "static",
        "media",
        "billing",
        "auth",
        "support",
        "mail",
        "blog",
        "docs",
        "status",
        "root",
        "veloce",
    }
)

SLUG_PATTERN = re.compile(r"\A[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])\Z")


def normalize_slug(value: str) -> str:
    """Strip surrounding whitespace and lowercase a candidate slug."""
    return value.strip().lower()


def validate_portfolio_slug(value: str) -> None:
    """Validate that a subdomain slug is safe, formatted, and unreserved."""
    if not isinstance(value, str):
        raise ValidationError("Slug must be a string.")
    normalized = normalize_slug(value)
    if not SLUG_PATTERN.match(normalized):
        raise ValidationError(
            "Slug must be 3-30 lowercase letters, digits, or hyphens, "
            "and cannot start or end with a hyphen."
        )
    if normalized in RESERVED_SLUGS:
        raise ValidationError(f"'{normalized}' is a reserved subdomain.")


class Portfolio(models.Model):
    """Represents a user portfolio served on a dedicated subdomain."""

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        ACTIVE = "ACTIVE", "Active"
        EXPIRED = "EXPIRED", "Expired"
        SUSPENDED = "SUSPENDED", "Suspended"

    class Theme(models.TextChoices):
        MINIMAL = "minimal", "Minimal"
        BENTO = "bento", "Bento"
        EDITORIAL = "editorial", "Editorial"
        RESEARCHER = "researcher", "Researcher"

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="portfolios",
    )
    slug = models.SlugField(
        max_length=30,
        unique=True,
        db_index=True,
        validators=[validate_portfolio_slug],
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    theme = models.CharField(
        max_length=16,
        choices=Theme.choices,
        default=Theme.MINIMAL,
    )
    vibe_prompt = models.TextField(blank=True, default="")
    site_json = models.JSONField(default=dict, blank=True)
    generation_count = models.PositiveSmallIntegerField(default=0)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["status", "expires_at"],
                name="portfolio_status_expires_idx",
            ),
        ]

    def __str__(self) -> str:
        """Return a readable identifier for this portfolio."""
        return f"{self.slug} ({self.status})"

    def clean_fields(self, exclude: Collection[str] | None = None) -> None:
        """Normalize slug casing before field-level validation runs."""
        excluded = exclude or ()
        if "slug" not in excluded and isinstance(self.slug, str):
            self.slug = normalize_slug(self.slug)
        super().clean_fields(exclude=exclude)

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Persist portfolio with a normalized lowercase slug."""
        update_fields = kwargs.get("update_fields")
        should_normalize = update_fields is None or "slug" in update_fields
        if should_normalize and isinstance(self.slug, str):
            self.slug = normalize_slug(self.slug)
        super().save(*args, **kwargs)

    @property
    def is_live(self) -> bool:
        """Return True when the portfolio is active and not yet expired."""
        return (
            self.status == self.Status.ACTIVE
            and self.expires_at is not None
            and self.expires_at > timezone.now()
        )

    def activate(self, duration_days: int) -> None:
        """Activate or stack renewal days onto this portfolio's expiry window."""
        if self.pk is None:
            raise ValueError("Save the portfolio before calling activate().")
        if self.status == self.Status.SUSPENDED:
            raise ValueError("Cannot activate a suspended portfolio.")
        if isinstance(duration_days, bool) or not isinstance(duration_days, int) or not (1 <= duration_days <= 3650):
            raise ValueError("duration_days must be a positive integer between 1 and 3650.")
        now = timezone.now()
        exp = self.expires_at
        if exp is not None and timezone.is_naive(exp):
            exp = timezone.make_aware(exp, datetime_timezone.utc)
        base = exp if self.status == self.Status.ACTIVE and exp is not None and exp > now else now
        self.expires_at = base + timedelta(days=duration_days)
        self.status = self.Status.ACTIVE
        self.save(update_fields=["status", "expires_at", "updated_at"])

    def suspend(self) -> None:
        """Immediately suspend this portfolio for abuse control."""
        if self.pk is None:
            raise ValueError("Save the portfolio before calling suspend().")
        self.status = self.Status.SUSPENDED
        self.save(update_fields=["status", "updated_at"])


class ReferralClick(models.Model):
    """Logs viral footer referral clicks without storing raw IP addresses."""

    slug = models.CharField(max_length=30, db_index=True)
    path = models.CharField(max_length=200, default="/")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["slug", "created_at"], name="refclick_slug_created_idx"),
        ]

    def __str__(self) -> str:
        """Return a readable summary of the referral click."""
        return f"ref:{self.slug} -> {self.path}"


class FunnelEvent(models.Model):
    """Tracks key product funnel events for staff analytics."""

    event_name = models.CharField(max_length=48, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="funnel_events",
    )
    portfolio = models.ForeignKey(
        Portfolio,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="funnel_events",
    )
    metadata_json = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["event_name", "created_at"], name="funnelevent_name_created_idx"),
        ]

    def __str__(self) -> str:
        """Return a readable label for this funnel event."""
        return f"{self.event_name} ({self.created_at:%Y-%m-%d})"


class AccountEmail(models.Model):
    """Verified recovery address, separate from published portfolio contact details."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="account_email")
    email = models.EmailField(max_length=254)
    nonce = models.UUIDField(default=uuid.uuid4, editable=False)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["email"], condition=models.Q(verified_at__isnull=False), name="unique_verified_recovery_email")]
