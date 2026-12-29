"""Models and slug rules for user portfolios."""

from datetime import timedelta
import re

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

SLUG_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$")


def validate_portfolio_slug(value: str) -> None:
    """Validate that a subdomain slug is safe, formatted, and unreserved."""
    if not isinstance(value, str) or not SLUG_PATTERN.match(value):
        raise ValidationError(
            "Slug must be 3-30 lowercase letters, digits, or hyphens, "
            "and cannot start or end with a hyphen."
        )
    if value in RESERVED_SLUGS:
        raise ValidationError(f"'{value}' is a reserved subdomain.")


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

    def __str__(self) -> str:
        """Return a readable identifier for this portfolio."""
        return f"{self.slug} ({self.status})"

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
        if self.status == self.Status.SUSPENDED:
            raise ValueError("Cannot activate a suspended portfolio.")
        if duration_days <= 0:
            raise ValueError("duration_days must be a positive integer.")
        now = timezone.now()
        base = (
            self.expires_at
            if self.status == self.Status.ACTIVE
            and self.expires_at is not None
            and self.expires_at > now
            else now
        )
        self.expires_at = base + timedelta(days=duration_days)
        self.status = self.Status.ACTIVE
        self.save(update_fields=["status", "expires_at", "updated_at"])

    def suspend(self) -> None:
        """Immediately suspend this portfolio for abuse control."""
        self.status = self.Status.SUSPENDED
        self.save(update_fields=["status", "updated_at"])
