"""Views for public portfolio subdomains."""

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from apps.portfolios.models import Portfolio
from apps.portfolios.services import get_theme_template, sanitize_site_data


def _render_status_page(
    request: HttpRequest,
    *,
    status_code: int,
    page_title: str,
    message: str,
    show_home_link: bool,
) -> HttpResponse:
    """Render a minimal status page without exposing portfolio content."""
    context = {
        "status_code": status_code,
        "page_title": page_title,
        "message": message,
        "show_home_link": show_home_link,
        "site_name": settings.SITE_NAME,
        "main_site_url": settings.MAIN_SITE_URL,
    }
    return render(request, "themes/status_page.html", context, status=status_code)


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
    return render(request, get_theme_template(portfolio.theme), context, status=200)


def public_portfolio_view(request: HttpRequest) -> HttpResponse:
    """Serve the public portfolio matching request.portfolio_slug."""
    slug: str | None = getattr(request, "portfolio_slug", None)
    portfolio = Portfolio.objects.filter(slug=slug).first() if slug else None
    return _render_gate_or_portfolio(request, portfolio)
