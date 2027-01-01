"""Views for public portfolio subdomains and tenant-scoped error pages."""

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_safe

from apps.portfolios.models import Portfolio, SLUG_PATTERN
from apps.portfolios.services import get_theme_template, sanitize_site_data


def _render_status_page(
    request: HttpRequest,
    *,
    status_code: int,
    page_title: str,
    message: str,
    show_home_link: bool,
) -> HttpResponse:
    """Render a minimal status page without caching or exposing portfolio content."""
    context = {
        "status_code": status_code,
        "page_title": page_title,
        "message": message,
        "show_home_link": show_home_link,
        "site_name": settings.SITE_NAME,
        "main_site_url": settings.MAIN_SITE_URL,
    }
    response = render(request, "themes/status_page.html", context, status=status_code)
    response["Cache-Control"] = "no-store"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def _render_gate_or_portfolio(
    request: HttpRequest, portfolio: Portfolio | None
) -> HttpResponse:
    """Enforce status and expiry checks before rendering a live portfolio."""
    if portfolio is None or portfolio.status == Portfolio.Status.DRAFT:
        return _render_status_page(
            request, status_code=404, page_title="Portfolio not found",
            message="This address is not live yet.", show_home_link=True,
        )
    if portfolio.status == Portfolio.Status.SUSPENDED:
        return _render_status_page(
            request, status_code=403, page_title="Portfolio unavailable",
            message="This page is currently unavailable.", show_home_link=False,
        )
    if not portfolio.is_live:
        msg = "The hosting window for this link has ended. The owner can reactivate it on the main site."
        return _render_status_page(
            request, status_code=410, page_title="This portfolio is paused",
            message=msg, show_home_link=True,
        )
    return _render_live_portfolio(request, portfolio)


def _render_live_portfolio(
    request: HttpRequest, portfolio: Portfolio
) -> HttpResponse:
    """Render a live portfolio using its selected theme and sanitized links."""
    context = {
        "portfolio": portfolio,
        "site": sanitize_site_data(portfolio.site_json),
        "site_name": settings.SITE_NAME,
        "main_site_url": settings.MAIN_SITE_URL,
    }
    response = render(request, get_theme_template(portfolio.theme), context, status=200)
    # Public data may become private immediately on expiry, deletion or suspension.
    response["Cache-Control"] = "no-store"
    return response


@require_safe
def public_portfolio_view(request: HttpRequest) -> HttpResponse:
    """Serve the public portfolio matching request.portfolio_slug."""
    slug = getattr(request, "portfolio_slug", None)
    if not isinstance(slug, str) or not SLUG_PATTERN.match(slug):
        return _render_gate_or_portfolio(request, None)
    portfolio = (
        Portfolio.objects.filter(slug=slug)
        .order_by()
        .only("slug", "status", "theme", "site_json", "expires_at")
        .first()
    )
    return _render_gate_or_portfolio(request, portfolio)


@require_safe
def subdomain_robots_txt(request: HttpRequest) -> HttpResponse:
    """Return a clean robots.txt allowing live portfolios and blocking indexing elsewhere."""
    slug = getattr(request, "portfolio_slug", None)
    is_live = bool(slug) and Portfolio.objects.filter(slug=slug, status=Portfolio.Status.ACTIVE, expires_at__gt=timezone.now()).exists()
    body = "User-agent: *\nAllow: /\n" if is_live else "User-agent: *\nDisallow: /\n"
    response = HttpResponse(body, content_type="text/plain; charset=utf-8")
    response["Cache-Control"] = "no-store"
    return response


def subdomain_error_400(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    """Render a standalone 400 page for tenant subdomains."""
    return _render_status_page(
        request, status_code=400, page_title="Bad request",
        message="This request could not be processed.", show_home_link=True,
    )


def subdomain_error_403(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    """Render a standalone 403 page for tenant subdomains."""
    return _render_status_page(
        request, status_code=403, page_title="Portfolio unavailable",
        message="This page is currently unavailable.", show_home_link=False,
    )


def subdomain_error_404(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    """Render a standalone 404 page for tenant subdomains."""
    return _render_status_page(
        request, status_code=404, page_title="Portfolio not found",
        message="This address is not live yet.", show_home_link=True,
    )


def subdomain_error_500(request: HttpRequest) -> HttpResponse:
    """Render a standalone 500 page for tenant subdomains."""
    return _render_status_page(
        request, status_code=500, page_title="Temporary issue",
        message="Something went wrong while loading this page.", show_home_link=True,
    )
