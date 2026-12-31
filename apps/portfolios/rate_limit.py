"""Lightweight Django cache-based rate limiting helpers."""

import hashlib
import hmac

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
        if parts:
            index = max(0, len(parts) - hops)
            return parts[index]
    return remote or "unknown"


def get_client_key(request: HttpRequest) -> str:
    """Return a privacy-safe rate-limit identifier without storing raw IPs."""
    user = getattr(request, "user", None)
    if user is not None and getattr(user, "is_authenticated", False):
        return f"u:{user.pk}"
    raw_ip = _extract_client_ip(request)
    secret = (settings.SECRET_KEY or "veloce").encode("utf-8")
    digest = hmac.new(secret, raw_ip.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
    return f"ip:{digest}"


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
