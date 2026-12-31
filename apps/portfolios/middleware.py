"""Middleware for subdomain routing and HTTP security headers."""

from collections.abc import Callable

from django.conf import settings
from django.core.exceptions import DisallowedHost
from django.http import HttpRequest, HttpResponse

from apps.portfolios.services import extract_subdomain_slug

_BASE_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data:; "
    "frame-src 'self'; "
    "frame-ancestors 'self'; "
    "form-action 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self';"
)

_SUBDOMAIN_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data:; "
    "frame-src 'none'; "
    "frame-ancestors 'none'; "
    "form-action 'none'; "
    "connect-src 'none'; "
    "object-src 'none'; "
    "base-uri 'none';"
)

_BILLING_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://checkout.razorpay.com; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: https://*.razorpay.com; "
    "frame-src 'self' https://api.razorpay.com https://checkout.razorpay.com; "
    "frame-ancestors 'none'; "
    "form-action 'self' https://api.razorpay.com; "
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
        try:
            host = request.get_host()
        except DisallowedHost:
            host = ""
        slug = extract_subdomain_slug(host, settings.BASE_DOMAIN)
        setattr(request, "portfolio_slug", slug)
        if slug is not None:
            request.urlconf = "config.subdomain_urls"
        return self.get_response(request)


class SecurityHeadersMiddleware:
    """Attach baseline security headers and CSP tuned per route type."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        """Store the next middleware or view callable."""
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        """Set CSP, nosniff, referrer, and permissions headers on every response."""
        response = self.get_response(request)
        if getattr(request, "portfolio_slug", None):
            csp = _SUBDOMAIN_CSP
        elif request.path.startswith("/billing/checkout/"):
            csp = _BILLING_CSP
        else:
            csp = _BASE_CSP
        response.setdefault("Content-Security-Policy", csp)
        response.setdefault("X-Content-Type-Options", "nosniff")
        response.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        return response
