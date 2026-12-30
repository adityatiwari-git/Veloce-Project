"""Middleware for routing portfolio subdomain requests to tenant URLs."""

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse

from apps.portfolios.services import extract_subdomain_slug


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
