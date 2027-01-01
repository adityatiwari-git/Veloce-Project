"""Privacy-safe referral click and product funnel event helpers."""

import logging
from typing import Any
from urllib.parse import urlsplit

from django.db import transaction

from apps.portfolios.models import FunnelEvent, Portfolio, RESERVED_SLUGS, ReferralClick, SLUG_PATTERN

logger = logging.getLogger(__name__)


def record_event(
    event_name: str,
    user: Any = None,
    portfolio: Portfolio | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Persist a lightweight product funnel event without breaking main flows."""
    auth_user = user if (user is not None and getattr(user, "is_authenticated", False)) else None
    try:
        # Isolate analytics DB errors from an enclosing payment/user transaction.
        with transaction.atomic():
            FunnelEvent.objects.create(
                event_name=str(event_name)[:48],
                user=auth_user,
                portfolio=portfolio,
                metadata_json=metadata if isinstance(metadata, dict) else {},
            )
    except Exception:
        logger.warning("Failed to record funnel event %s", event_name)


def record_referral_click(raw_slug: Any, path: str = "/") -> bool:
    """Log a valid referral click only when the referenced portfolio exists."""
    if not isinstance(raw_slug, str):
        return False
    slug = raw_slug.strip().lower()
    if not slug or slug in RESERVED_SLUGS or not SLUG_PATTERN.match(slug):
        return False
    try:
        with transaction.atomic():
            if not Portfolio.objects.filter(slug=slug).exists():
                return False
            clean_path = (urlsplit(str(path or "/")).path or "/")[:200]
            ReferralClick.objects.create(slug=slug, path=clean_path)
    except Exception:
        logger.warning("Failed to record referral click for %s", slug)
        return False
    record_event("footer_clicked", metadata={"slug": slug})
    return True
