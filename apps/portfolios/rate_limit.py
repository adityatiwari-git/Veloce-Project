"""Lightweight Django cache-based rate limiting helpers."""

import hashlib

from django.core.cache import cache
from django.http import HttpRequest, HttpResponse


def get_client_key(request: HttpRequest) -> str:
    """Return a privacy-safe rate-limit identifier without storing raw IPs."""
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return f"u:{user.pk}"
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    raw_ip = forwarded.split(",", 1)[0].strip() if forwarded else request.META.get("REMOTE_ADDR", "")
    digest = hashlib.sha256(raw_ip.encode("utf-8")).hexdigest()[:16]
    return f"ip:{digest}"


def is_rate_limited(bucket: str, identifier: str, limit: int, window_seconds: int) -> bool:
    """Increment a cache counter and return True when the request limit is exceeded."""
    key = f"rl:{bucket}:{identifier}"
    added = cache.add(key, 1, timeout=window_seconds)
    if added:
        return False
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=window_seconds)
        return False
    return count > limit


def rate_limit_response(
    message: str = "Too many requests. Please wait a moment and try again.",
) -> HttpResponse:
    """Return a calm plain-English HTTP 429 response."""
    return HttpResponse(message, status=429, content_type="text/plain; charset=utf-8")
