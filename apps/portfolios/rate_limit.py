"""Lightweight Django cache-based rate limiting helpers."""

import hashlib
import hmac
import ipaddress

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest, HttpResponse


def _extract_client_ip(request: HttpRequest) -> str:
    """Extract client IP using configured right-side trusted proxy hop count."""
    hops = max(0, int(getattr(settings, "TRUSTED_PROXY_COUNT", 0)))
    remote = (request.META.get("REMOTE_ADDR") or "").strip()
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if hops > 0 and forwarded:
        parts = [item.strip() for item in forwarded.split(",") if item.strip()]
        if len(parts) >= hops:
            remote = parts[-hops]
    try:
        return str(ipaddress.ip_address(remote))
    except ValueError:
        return "unknown"


def get_client_key(request: HttpRequest) -> str:
    """Return a privacy-safe rate-limit identifier without storing raw IPs."""
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        return f"u:{user.pk}"
    return get_ip_key(request)


def get_ip_key(request: HttpRequest) -> str:
    """Return a privacy-safe network key even for authenticated callers."""
    raw_ip = _extract_client_ip(request)
    secret = (settings.SECRET_KEY or "veloce").encode("utf-8")
    digest = hmac.new(secret, raw_ip.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
    return f"ip:{digest}"


def ai_request_rate_limited(request: HttpRequest) -> bool:
    """Bound expensive AI attempts per account, network and deployment across drafts."""
    from apps.billing.services import has_paid_order

    account = get_client_key(request)
    daily = max(0, int(getattr(settings, "AI_PAID_DAILY_ATTEMPTS", 10) if has_paid_order(request.user)
                      else getattr(settings, "AI_FREE_DAILY_ATTEMPTS", 2)))
    return (
        is_rate_limited("ai", account, limit=6, window_seconds=60)
        or is_rate_limited("ai_account_daily", account, limit=daily, window_seconds=86400)
        or is_rate_limited("ai_network_daily", get_ip_key(request), limit=int(getattr(settings, "AI_IP_DAILY_ATTEMPTS", 20)), window_seconds=86400)
        or is_rate_limited("ai_deployment_daily", "all", limit=int(getattr(settings, "AI_GLOBAL_DAILY_ATTEMPTS", 200)), window_seconds=86400)
    )


def is_rate_limited(bucket: str, identifier: str, limit: int, window_seconds: int) -> bool:
    """Increment a cache counter atomically and return True when over limit."""
    if limit <= 0 or window_seconds <= 0:
        return True
    key = f"rl:{bucket}:{identifier}"
    for _ in range(3):
        if cache.add(key, 1, timeout=window_seconds):
            return False
        try:
            return cache.incr(key) > limit
        except ValueError:
            continue
    return True


def rate_limit_response(
    message: str = "Too many requests. Please wait a moment and try again.",
    retry_after: int = 60,
) -> HttpResponse:
    """Return a calm plain-English HTTP 429 response with Retry-After."""
    response = HttpResponse(message, status=429, content_type="text/plain; charset=utf-8")
    response["Retry-After"] = str(max(1, int(retry_after)))
    return response
