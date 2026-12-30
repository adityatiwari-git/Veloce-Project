"""Privacy-safe referral click and product funnel event helpers."""

from typing import Any

from apps.portfolios.models import FunnelEvent, Portfolio, ReferralClick, SLUG_PATTERN


def record_event(
    event_name: str,
    user: Any = None,
    portfolio: Portfolio | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Persist a lightweight product funnel event."""
    auth_user = user if (user is not None and getattr(user, "is_authenticated", False)) else None
    FunnelEvent.objects.create(
        event_name=event_name[:48],
        user=auth_user,
        portfolio=portfolio,
        metadata_json=metadata or {},
    )


def record_referral_click(raw_slug: str, path: str = "/") -> bool:
    """Log a valid footer referral click without storing any raw IP address."""
    slug = (raw_slug or "").strip().lower()
    if not SLUG_PATTERN.match(slug):
        return False
    ReferralClick.objects.create(slug=slug, path=(path or "/")[:200])
    record_event("footer_clicked", metadata={"slug": slug})
    return True
