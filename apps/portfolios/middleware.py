"""Middleware for subdomain routing and HTTP security headers."""

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse

from apps.portfolios.services import extract_subdomain_slug

_BASE_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https:; "
    "frame-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self';"
)

_BILLING_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://checkout.razorpay.com; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https:; "
    "frame-src 'self' https://api.razorpay.com https://checkout.razorpay.com; "
    "connect-src 'self' https://api.razorpay.com https://lumberjack.razorpay.com; "
    "object-src 'none'; "
    "base-uri 'self';"
)


class SubdomainRoutingMiddleware:
    """Attach portfolio_slug and switch urlconf for valid tenant subdomains."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        """Store the next middleware or view callable."""
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Route tenant subdomain hosts to config.subdomain_urls."""
        slug = extract_subdomain_slug(request.get_host(), settings.BASE_DOMAIN)
        setattr(request, "portfolio_slug", slug)
        if slug is not None:
            request.urlconf = "config.subdomain_urls"
        return self.get_response(request)


class SecurityHeadersMiddleware:
    """Attach baseline security headers and CSP tuned for billing checkout."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        """Store the next middleware or view callable."""
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Set CSP, nosniff, referrer, and framing headers on every response."""
        response = self.get_response(request)
        csp = _BILLING_CSP if request.path.startswith("/billing/") else _BASE_CSP
        response.setdefault("Content-Security-Policy", csp)
        response.setdefault("X-Content-Type-Options", "nosniff")
        response.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.setdefault("X-Frame-Options", "SAMEORIGIN")
        return response
