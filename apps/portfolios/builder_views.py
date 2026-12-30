"""Builder, landing, dashboard, and private preview views."""

import json
from typing import Any

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from pydantic import ValidationError as PydanticValidationError

from apps.portfolios.ai_service import PortfolioGenerationError, build_manual_site_config
from apps.portfolios.analytics import record_event, record_referral_click
from apps.portfolios.models import Portfolio, normalize_slug, validate_portfolio_slug
from apps.portfolios.rate_limit import get_client_key, is_rate_limited, rate_limit_response
from apps.portfolios.schemas import SiteConfig
from apps.portfolios.services import (
    GenerationLimitError,
    generate_and_save_portfolio_config,
    get_theme_template,
    sanitize_site_data,
)
from apps.portfolios.validators import sanitize_vibe_prompt, validate_pdf_upload


def build_portfolio_live_url(slug: str) -> str:
    """Build the public subdomain URL for a given slug using active env settings."""
    if settings.DEBUG:
        return f"http://{slug}.{settings.BASE_DOMAIN}:8000/"
    return f"https://{slug}.{settings.BASE_DOMAIN}/"


def _portfolio_card_meta(portfolio: Portfolio) -> dict[str, Any]:
    """Build display metadata for a portfolio card on the owner dashboard."""
    now = timezone.now()
    if portfolio.status == Portfolio.Status.SUSPENDED:
        state_key, state_label = "suspended", "Suspended"
    elif portfolio.is_live:
        state_key, state_label = "live", "Live"
    elif portfolio.status == Portfolio.Status.DRAFT:
        state_key, state_label = "draft", "Draft"
    else:
        state_key, state_label = "expired", "Expired"
    days_left = 0
    if portfolio.expires_at and portfolio.expires_at > now and portfolio.status == Portfolio.Status.ACTIVE:
        days_left = max(1, (portfolio.expires_at - now).days)
    return {
        "portfolio": portfolio,
        "state_key": state_key,
        "state_label": state_label,
        "days_left": days_left,
        "live_url": build_portfolio_live_url(portfolio.slug),
    }


def _demo_example_links() -> list[dict[str, str]]:
    """Return example theme links built dynamically from BASE_DOMAIN."""
    return [
        {"label": "Minimal", "slug": "demo-live", "url": build_portfolio_live_url("demo-live")},
        {"label": "Bento", "slug": "demo-bento", "url": build_portfolio_live_url("demo-bento")},
        {"label": "Editorial", "slug": "demo-editorial", "url": build_portfolio_live_url("demo-editorial")},
        {"label": "Researcher", "slug": "demo-researcher", "url": build_portfolio_live_url("demo-researcher")},
    ]


@require_GET
def landing_view(request: HttpRequest) -> HttpResponse:
    """Render the main landing page and save any referral slug to the session."""
    ref = (request.GET.get("ref") or "").strip().lower()
    if ref and len(ref) <= 30:
        request.session["referred_by_slug"] = ref
        record_referral_click(ref, request.path)
    record_event("landing_viewed", user=request.user)
    return render(request, "builder/landing.html", {"examples": _demo_example_links()})


@require_GET
def privacy_view(request: HttpRequest) -> HttpResponse:
    """Render the plain-English privacy policy page."""
    return render(request, "builder/privacy.html")


@require_GET
def terms_view(request: HttpRequest) -> HttpResponse:
    """Render the plain-English terms of use page."""
    return render(request, "builder/terms.html")


@require_GET
def offline_view(request: HttpRequest) -> HttpResponse:
    """Render the lightweight offline fallback page for PWA support."""
    return render(request, "builder/offline.html")


@require_GET
def check_slug_api(request: HttpRequest) -> JsonResponse:
    """Check subdomain slug format and availability with cache rate limiting."""
    if is_rate_limited("slug", get_client_key(request), limit=40, window_seconds=60):
        return JsonResponse({"available": False, "message": "Slow down and try again shortly."}, status=429)
    slug = normalize_slug(request.GET.get("slug", ""))
    try:
        validate_portfolio_slug(slug)
    except ValidationError as exc:
        return JsonResponse({"available": False, "message": exc.messages[0]})
    exists = Portfolio.objects.filter(slug=slug).exists()
    if exists:
        return JsonResponse({"available": False, "message": f"{slug} is already taken."})
    return JsonResponse({"available": True, "message": f"{slug}.{settings.BASE_DOMAIN} is available."})


def _parse_manual_payload(post: Any) -> dict[str, Any]:
    """Extract manual portfolio form fields into a SiteConfig-ready dict."""
    projects = []
    if (post.get("project_title") or "").strip():
        projects.append(
            {
                "title": post.get("project_title", ""),
                "description": post.get("project_description", ""),
                "url": post.get("project_url", ""),
            }
        )
    links = []
    if (post.get("link_url") or "").strip():
        links.append({"label": post.get("link_label") or "Link", "url": post.get("link_url", "")})
    return {
        "name": post.get("manual_name", ""),
        "headline": post.get("manual_headline", ""),
        "location": post.get("manual_location", ""),
        "email": post.get("manual_email", ""),
        "bio": post.get("manual_bio", ""),
        "skills": post.get("manual_skills", ""),
        "links": links,
        "projects": projects,
    }


def _handle_create_post(request: HttpRequest) -> tuple[Portfolio | None, str]:
    """Validate slug, theme, and PDF or manual payload to create a DRAFT portfolio."""
    slug = normalize_slug(request.POST.get("slug", ""))
    theme = request.POST.get("theme", Portfolio.Theme.MINIMAL)
    vibe = sanitize_vibe_prompt(request.POST.get("vibe_prompt", ""))
    mode = request.POST.get("mode", "pdf")
    try:
        validate_portfolio_slug(slug)
    except ValidationError as exc:
        return None, exc.messages[0]
    if Portfolio.objects.filter(slug=slug).exists():
        return None, f"{slug} is already taken."
    if theme not in Portfolio.Theme.values:
        return None, "Please pick a valid theme."
    return _create_draft_by_mode(request, slug, theme, vibe, mode)


def _create_draft_by_mode(
    request: HttpRequest, slug: str, theme: str, vibe: str, mode: str
) -> tuple[Portfolio | None, str]:
    """Create the portfolio draft using either manual input or PDF extraction."""
    if mode == "manual":
        config = build_manual_site_config(_parse_manual_payload(request.POST))
        portfolio = Portfolio.objects.create(
            owner=request.user, slug=slug, theme=theme, vibe_prompt=vibe,
            site_json=config.model_dump(), status=Portfolio.Status.DRAFT,
        )
        record_event("portfolio_created", user=request.user, portfolio=portfolio, metadata={"mode": "manual"})
        return portfolio, ""
    if is_rate_limited("ai", get_client_key(request), limit=6, window_seconds=60):
        return None, "Too many generation attempts. Wait a minute and try again."
    try:
        pdf_bytes = validate_pdf_upload(request.FILES.get("resume_pdf"))
    except ValidationError as exc:
        return None, exc.messages[0]
    portfolio = Portfolio.objects.create(
        owner=request.user, slug=slug, theme=theme, vibe_prompt=vibe,
        status=Portfolio.Status.DRAFT,
    )
    try:
        generate_and_save_portfolio_config(portfolio.pk, pdf_bytes, vibe)
    except (PortfolioGenerationError, GenerationLimitError) as exc:
        portfolio.delete()
        return None, str(exc)
    record_event("portfolio_created", user=request.user, portfolio=portfolio, metadata={"mode": "pdf"})
    return portfolio, ""


@login_required
@require_http_methods(["GET", "POST"])
def create_portfolio_view(request: HttpRequest) -> HttpResponse:
    """Render the portfolio builder form and handle PDF or manual draft creation."""
    error = ""
    if request.method == "POST":
        portfolio, error = _handle_create_post(request)
        if portfolio is not None:
            return redirect(f"/preview/{portfolio.pk}/")
    context = {
        "themes": Portfolio.Theme.choices,
        "error": error,
        "posted": request.POST if request.method == "POST" else {},
        "vibe_chips": ["Software intern", "Research & bioinformatics", "Campus placement"],
    }
    return render(request, "builder/create.html", context)


@login_required
@require_GET
def dashboard_view(request: HttpRequest) -> HttpResponse:
    """Display the signed-in owner's portfolios with filter tabs and actions."""
    portfolios = Portfolio.objects.filter(owner=request.user).order_by("-updated_at")
    cards = [_portfolio_card_meta(item) for item in portfolios]
    return render(request, "builder/dashboard.html", {"cards": cards})


@login_required
@require_POST
def delete_portfolio_view(request: HttpRequest, portfolio_id: int) -> HttpResponse:
    """Delete an owner's portfolio while protecting records tied to billing rows."""
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    try:
        portfolio.delete()
        messages.success(request, f"Deleted {portfolio.slug}.")
    except ProtectedError:
        messages.error(
            request,
            "This portfolio has payment receipts attached and cannot be deleted.",
        )
    return redirect("/dashboard/")


@login_required
@require_GET
def preview_view(request: HttpRequest, portfolio_id: int) -> HttpResponse:
    """Render the private owner-only preview workspace and inline editor."""
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    record_event("preview_viewed", user=request.user, portfolio=portfolio)
    remaining = max(0, settings.MAX_FREE_GENERATIONS - portfolio.generation_count)
    context = {
        "portfolio": portfolio,
        "themes": Portfolio.Theme.choices,
        "site_json_text": json.dumps(portfolio.site_json or {}, indent=2),
        "generations_remaining": remaining,
        "live_url": build_portfolio_live_url(portfolio.slug),
    }
    return render(request, "builder/preview.html", context)


@login_required
@require_GET
def preview_render_view(request: HttpRequest, portfolio_id: int) -> HttpResponse:
    """Render the isolated iframe preview using the portfolio's active theme."""
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    template = get_theme_template(portfolio.theme)
    context = {
        "portfolio": portfolio,
        "site": sanitize_site_data(portfolio.site_json),
        "site_name": settings.SITE_NAME,
        "main_site_url": settings.MAIN_SITE_URL,
    }
    return render(request, template, context)


@login_required
@require_POST
def switch_theme_view(request: HttpRequest, portfolio_id: int) -> JsonResponse:
    """Update the owner's selected theme after checking valid choices."""
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    theme = (request.POST.get("theme") or "").strip().lower()
    if theme not in Portfolio.Theme.values:
        return JsonResponse({"ok": False, "error": "Invalid theme choice."}, status=400)
    portfolio.theme = theme
    portfolio.save(update_fields=["theme", "updated_at"])
    record_event("theme_switched", user=request.user, portfolio=portfolio, metadata={"theme": theme})
    return JsonResponse({"ok": True, "theme": theme})


@login_required
@require_POST
def edit_inline_view(request: HttpRequest, portfolio_id: int) -> JsonResponse:
    """Re-validate inline JSON edits through SiteConfig before persisting."""
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    raw = request.POST.get("site_json", "")
    try:
        parsed = json.loads(raw)
        config = SiteConfig.model_validate(parsed)
    except (json.JSONDecodeError, PydanticValidationError):
        return JsonResponse(
            {"ok": False, "error": "Please provide valid portfolio JSON matching the allowed fields."},
            status=400,
        )
    portfolio.site_json = config.model_dump()
    portfolio.save(update_fields=["site_json", "updated_at"])
    return JsonResponse({"ok": True, "site_json": portfolio.site_json})


@login_required
@require_POST
def regenerate_portfolio_view(request: HttpRequest, portfolio_id: int) -> HttpResponse:
    """Regenerate a draft portfolio from a newly uploaded PDF within the free cap."""
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    if is_rate_limited("ai", get_client_key(request), limit=6, window_seconds=60):
        return rate_limit_response()
    try:
        pdf_bytes = validate_pdf_upload(request.FILES.get("resume_pdf"))
        vibe = sanitize_vibe_prompt(request.POST.get("vibe_prompt", portfolio.vibe_prompt))
        generate_and_save_portfolio_config(portfolio.pk, pdf_bytes, vibe)
        messages.success(request, "Portfolio updated from your PDF.")
    except (ValidationError, GenerationLimitError, PortfolioGenerationError) as exc:
        msg = exc.messages[0] if isinstance(exc, ValidationError) else str(exc)
        messages.error(request, msg)
    return redirect(f"/preview/{portfolio.pk}/")
