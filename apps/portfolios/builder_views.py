"""Builder, landing, dashboard, and private preview views."""

import json
import math
from typing import Any

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from pydantic import ValidationError as PydanticValidationError

from apps.portfolios.ai_service import PortfolioGenerationError, build_manual_site_config
from apps.portfolios.analytics import record_event, record_referral_click
from apps.portfolios.auth_views import capture_ref
from apps.portfolios.design_tokens import (
    ACCENT_PRESETS,
    FONT_PRESETS,
    SURFACE_PRESETS,
    sanitize_design_options,
)
from apps.portfolios.models import Portfolio, normalize_slug, validate_portfolio_slug
from apps.portfolios.rate_limit import ai_request_rate_limited, get_client_key, is_rate_limited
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


def _portfolio_card_meta(portfolio: Portfolio, now: Any) -> dict[str, Any]:
    """Build display metadata for a portfolio card on the owner dashboard."""
    if portfolio.status == Portfolio.Status.SUSPENDED:
        state_key, state_label = "suspended", "Suspended"
    elif portfolio.status == Portfolio.Status.ACTIVE and portfolio.expires_at is not None and portfolio.expires_at > now:
        state_key, state_label = "live", "Live"
    elif portfolio.status == Portfolio.Status.DRAFT:
        state_key, state_label = "draft", "Draft"
    else:
        state_key, state_label = "expired", "Expired"
    days_left = 0
    if state_key == "live" and portfolio.expires_at is not None:
        days_left = max(1, math.ceil((portfolio.expires_at - now).total_seconds() / 86400))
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
    """Render the main landing page and save any valid referral slug to the session."""
    ref = capture_ref(request)
    if ref:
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
    """Render the standalone offline fallback page for PWA support."""
    return render(request, "builder/offline.html")


@require_GET
def check_slug_api(request: HttpRequest) -> JsonResponse:
    """Check subdomain slug availability for signed-in users only."""
    if not request.user.is_authenticated:
        return JsonResponse(
            {"available": False, "message": "Please sign in to check subdomain availability."},
            status=401,
        )
    if is_rate_limited("slug", get_client_key(request), limit=40, window_seconds=60):
        return JsonResponse({"available": False, "message": "Slow down and try again shortly."}, status=429)
    slug = normalize_slug(request.GET.get("slug", ""))
    try:
        validate_portfolio_slug(slug)
    except ValidationError as exc:
        return JsonResponse({"available": False, "message": exc.messages[0]})
    if Portfolio.objects.filter(slug=slug).exists():
        return JsonResponse({"available": False, "message": f"{slug} is already taken."})
    display = getattr(settings, "DISPLAY_DOMAIN", settings.BASE_DOMAIN)
    return JsonResponse({"available": True, "message": f"{slug}.{display} is available."})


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
    publications = []
    if (post.get("publication_title") or "").strip():
        publications.append({key: post.get(f"publication_{key}", "") for key in ("title", "venue", "year", "url")})
    return {
        "name": post.get("manual_name", ""),
        "headline": post.get("manual_headline", ""),
        "location": post.get("manual_location", ""),
        "email": post.get("manual_email", ""),
        "bio": post.get("manual_bio", ""),
        "skills": post.get("manual_skills", ""),
        "orcid_url": post.get("manual_orcid_url", ""),
        "coursework": post.get("manual_coursework", ""),
        "publications": publications,
        "design": sanitize_design_options(
            {"accent": post.get("accent"), "surface": post.get("surface"), "font_pair": post.get("font_pair")}
        ),
        "links": links,
        "projects": projects,
    }


def _reserve_draft(request: HttpRequest, slug: str, theme: str, vibe: str, site_json: dict[str, Any]) -> tuple[Portfolio | None, str]:
    """Serialize free-tier entitlement checks and draft creation across requests."""
    from apps.billing.services import can_create_portfolio

    try:
        with transaction.atomic():
            owner = get_user_model().objects.select_for_update().get(pk=request.user.pk)
            if not can_create_portfolio(owner):
                return None, "Your free account already includes a portfolio."
            portfolio = Portfolio.objects.create(owner=owner, slug=slug, theme=theme, vibe_prompt=vibe,
                                                 site_json=site_json, status=Portfolio.Status.DRAFT)
    except IntegrityError:
        return None, f"{slug} is already taken."
    return portfolio, ""


def _create_manual_draft(request: HttpRequest, slug: str, theme: str, vibe: str) -> tuple[Portfolio | None, str]:
    """Validate and save a manually entered draft portfolio."""
    cfg = build_manual_site_config(_parse_manual_payload(request.POST))
    if not cfg.name:
        return None, "Please enter your name for your portfolio."
    portfolio, error = _reserve_draft(request, slug, theme, vibe, cfg.model_dump())
    if portfolio is None:
        return None, error
    record_event("portfolio_created", user=request.user, portfolio=portfolio, metadata={"mode": "manual"})
    return portfolio, ""


def _create_pdf_draft(request: HttpRequest, slug: str, theme: str, vibe: str) -> tuple[Portfolio | None, str]:
    """Validate PDF first, reserve slug safely, run Gemini, and persist design choices."""
    try:
        pdf_bytes = validate_pdf_upload(request.FILES.get("resume_pdf"))
    except ValidationError as exc:
        return None, exc.messages[0]
    if ai_request_rate_limited(request):
        return None, "AI generation limit reached. Try again later or use Manual Entry."
    chosen_design = sanitize_design_options({k: request.POST.get(k) for k in ("accent", "surface", "font_pair")})
    portfolio, error = _reserve_draft(request, slug, theme, vibe, {"design": chosen_design})
    if portfolio is None:
        return None, error
    try:
        generate_and_save_portfolio_config(portfolio.pk, pdf_bytes, vibe)
    except (PortfolioGenerationError, GenerationLimitError) as exc:
        # A draft can be edited or paid for from another tab as extraction runs.
        # Only remove this original empty, untouched reservation.
        try:
            Portfolio.objects.filter(pk=portfolio.pk, status=Portfolio.Status.DRAFT,
                                     updated_at=portfolio.updated_at, generation_count=0).delete()
        except ProtectedError:
            pass
        return None, str(exc)
    record_event("portfolio_created", user=request.user, portfolio=portfolio, metadata={"mode": "pdf"})
    return portfolio, ""


def _handle_create_post(request: HttpRequest) -> tuple[Portfolio | None, str]:
    """Validate slug, theme, and mode before creating a DRAFT portfolio."""
    slug = normalize_slug(request.POST.get("slug", ""))
    theme = (request.POST.get("theme") or Portfolio.Theme.MINIMAL).strip().lower()
    vibe = sanitize_vibe_prompt(request.POST.get("vibe_prompt", ""))
    mode = (request.POST.get("mode") or "pdf").strip().lower()
    try:
        validate_portfolio_slug(slug)
    except ValidationError as exc:
        return None, exc.messages[0]
    if Portfolio.objects.filter(slug=slug).exists():
        return None, f"{slug} is already taken."
    if theme not in Portfolio.Theme.values:
        return None, "Please pick a valid theme."
    if mode not in {"pdf", "manual"}:
        return None, "Please select PDF upload or Manual entry."
    if mode == "manual":
        return _create_manual_draft(request, slug, theme, vibe)
    return _create_pdf_draft(request, slug, theme, vibe)


def _posted_create_state(post: Any) -> dict[str, Any]:
    """Normalize re-rendered form state so invalid preset values never stick."""
    state = {key: post.get(key, "") for key in post.keys() if key != "csrfmiddlewaretoken"}
    design = sanitize_design_options({"accent": post.get("accent"), "surface": post.get("surface"), "font_pair": post.get("font_pair")})
    state.update(design)
    theme = (post.get("theme") or Portfolio.Theme.MINIMAL).strip().lower()
    state["theme"] = theme if theme in Portfolio.Theme.values else Portfolio.Theme.MINIMAL
    mode = (post.get("mode") or "pdf").strip().lower()
    state["mode"] = mode if mode in {"pdf", "manual"} else "pdf"
    return state


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def create_portfolio_view(request: HttpRequest) -> HttpResponse:
    """Render the portfolio builder form, enforcing one build on the free tier."""
    from apps.billing.services import can_create_portfolio

    if not can_create_portfolio(request.user):
        messages.info(request, "Your free account includes 1 portfolio. Choose a paid plan to create more.")
        existing = Portfolio.objects.filter(owner=request.user).order_by("-updated_at").first()
        if existing is not None and existing.status != Portfolio.Status.SUSPENDED:
            return redirect("billing_checkout", portfolio_id=existing.pk)
        return redirect("dashboard")
    error = ""
    posted: dict[str, Any] = {"mode": "manual"} if getattr(settings, "LAUNCH_PREVIEW", False) and not settings.GEMINI_API_KEY else {}
    if request.method == "POST":
        portfolio, error = _handle_create_post(request)
        if portfolio is not None:
            return redirect("preview", portfolio_id=portfolio.pk)
        posted = _posted_create_state(request.POST)
    context = {
        "themes": Portfolio.Theme.choices,
        "accent_presets": ACCENT_PRESETS,
        "surface_presets": SURFACE_PRESETS,
        "font_presets": FONT_PRESETS,
        "error": error,
        "posted": posted,
        "vibe_chips": ["Software intern", "Research & bioinformatics", "Campus placement"],
    }
    return render(request, "builder/create.html", context)


@never_cache
@login_required
@require_GET
def dashboard_view(request: HttpRequest) -> HttpResponse:
    """Display the signed-in owner's portfolios, summary counts, and trial status."""
    from apps.billing.services import can_create_portfolio, has_paid_order, has_used_free_trial

    now = timezone.now()
    portfolios = Portfolio.objects.filter(owner=request.user).order_by("-updated_at")
    cards = [_portfolio_card_meta(item, now) for item in portfolios]
    stats = {
        "total": len(cards),
        "live": sum(1 for c in cards if c["state_key"] == "live"),
        "draft": sum(1 for c in cards if c["state_key"] == "draft"),
        "expired": sum(1 for c in cards if c["state_key"] == "expired"),
        "suspended": sum(1 for c in cards if c["state_key"] == "suspended"),
    }
    ctx = {
        "cards": cards,
        "stats": stats,
        "trial_used": has_used_free_trial(request.user),
        "has_paid": has_paid_order(request.user),
        "can_create": can_create_portfolio(request.user),
    }
    return render(request, "builder/dashboard.html", ctx)


@login_required
@require_POST
def delete_portfolio_view(request: HttpRequest, portfolio_id: int) -> HttpResponse:
    """Delete an owner's portfolio while protecting records tied to billing rows."""
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    try:
        portfolio.delete()
        messages.success(request, f"Deleted {portfolio.slug}.")
    except ProtectedError:
        messages.error(request, "This portfolio has billing orders attached and cannot be deleted.")
    return redirect("dashboard")


@never_cache
@login_required
@require_GET
def preview_view(request: HttpRequest, portfolio_id: int) -> HttpResponse:
    """Render the private owner-only studio preview and visual form editor."""
    from apps.billing.services import has_used_free_trial

    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    record_event("preview_viewed", user=request.user, portfolio=portfolio)
    remaining = max(0, settings.MAX_FREE_GENERATIONS - portfolio.generation_count)
    safe_site = sanitize_site_data(portfolio.site_json)
    editor_payload = {k: v for k, v in safe_site.items() if k not in {"design_vars", "display_name", "initial"}}
    trial_eligible = not getattr(settings, "LAUNCH_PREVIEW", False) and not has_used_free_trial(request.user) and not portfolio.is_live and portfolio.status != Portfolio.Status.SUSPENDED
    context = {
        "portfolio": portfolio,
        "themes": Portfolio.Theme.choices,
        "accent_presets": ACCENT_PRESETS,
        "surface_presets": SURFACE_PRESETS,
        "font_presets": FONT_PRESETS,
        "current_design": safe_site["design"],
        "site_json_text": json.dumps(editor_payload, indent=2, ensure_ascii=False),
        "generations_remaining": remaining,
        "live_url": build_portfolio_live_url(portfolio.slug),
        "trial_eligible": trial_eligible,
    }
    return render(request, "builder/preview.html", context)


@never_cache
@login_required
@require_GET
@xframe_options_sameorigin
def preview_render_view(request: HttpRequest, portfolio_id: int) -> HttpResponse:
    """Render the isolated same-origin iframe preview using the active theme."""
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    context = {
        "portfolio": portfolio,
        "site": sanitize_site_data(portfolio.site_json),
        "is_preview": True,
        "site_name": settings.SITE_NAME,
        "main_site_url": settings.MAIN_SITE_URL,
    }
    return render(request, get_theme_template(portfolio.theme), context)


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


def _merge_design_post(existing: dict[str, Any], post: Any) -> dict[str, str]:
    """Merge only valid allowlisted design keys from POST into existing choices."""
    current = sanitize_design_options(existing.get("design"))
    valid_maps = {"accent": ACCENT_PRESETS, "surface": SURFACE_PRESETS, "font_pair": FONT_PRESETS}
    for key, allowed in valid_maps.items():
        candidate = (post.get(key) or "").strip().lower()
        if candidate in allowed:
            current[key] = candidate
    return current


@login_required
@require_POST
def update_design_view(request: HttpRequest, portfolio_id: int) -> JsonResponse:
    """Atomically persist allowlisted accent, surface, font pairing, and theme choices."""
    theme = (request.POST.get("theme") or "").strip().lower()
    if theme and theme not in Portfolio.Theme.values:
        return JsonResponse({"ok": False, "error": "Invalid theme choice."}, status=400)
    with transaction.atomic():
        portfolio = get_object_or_404(
            Portfolio.objects.select_for_update(), pk=portfolio_id, owner=request.user
        )
        current = dict(portfolio.site_json) if isinstance(portfolio.site_json, dict) else {}
        design = _merge_design_post(current, request.POST)
        current["design"] = design
        portfolio.site_json = current
        fields = ["site_json", "updated_at"]
        if theme:
            portfolio.theme = theme
            fields.append("theme")
        portfolio.save(update_fields=fields)
    record_event("theme_switched", user=request.user, portfolio=portfolio, metadata={"design": design})
    return JsonResponse({"ok": True, "design": design, "theme": portfolio.theme})


@login_required
@require_POST
def edit_inline_view(request: HttpRequest, portfolio_id: int) -> JsonResponse:
    """Re-validate inline JSON edits through SiteConfig while preserving design choices."""
    raw = request.POST.get("site_json", "")
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError("Top-level JSON must be an object.")
        config = SiteConfig.model_validate(parsed)
    except (json.JSONDecodeError, ValueError, PydanticValidationError):
        return JsonResponse(
            {"ok": False, "error": "Please provide valid portfolio JSON matching the allowed fields."},
            status=400,
        )
    with transaction.atomic():
        portfolio = get_object_or_404(
            Portfolio.objects.select_for_update(), pk=portfolio_id, owner=request.user
        )
        payload = config.model_dump()
        if "design" not in parsed:
            previous = portfolio.site_json if isinstance(portfolio.site_json, dict) else {}
            payload["design"] = sanitize_design_options(previous.get("design"))
        portfolio.site_json = payload
        portfolio.save(update_fields=["site_json", "updated_at"])
    return JsonResponse({"ok": True, "site_json": portfolio.site_json})


@login_required
@require_POST
def regenerate_portfolio_view(request: HttpRequest, portfolio_id: int) -> HttpResponse:
    """Regenerate a draft portfolio from a new PDF after checking limits and validity."""
    portfolio = get_object_or_404(Portfolio, pk=portfolio_id, owner=request.user)
    if portfolio.status == Portfolio.Status.SUSPENDED:
        messages.error(request, "Suspended portfolios cannot be regenerated.")
        return redirect("preview", portfolio_id=portfolio.pk)
    if portfolio.generation_count >= settings.MAX_FREE_GENERATIONS:
        messages.error(request, f"Free generation limit ({settings.MAX_FREE_GENERATIONS}) reached. Edit text inline instead.")
        return redirect("preview", portfolio_id=portfolio.pk)
    try:
        pdf_bytes = validate_pdf_upload(request.FILES.get("resume_pdf"))
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect("preview", portfolio_id=portfolio.pk)
    if ai_request_rate_limited(request):
        messages.error(request, "AI generation limit reached. Try again later or edit text inline.")
        return redirect("preview", portfolio_id=portfolio.pk)
    try:
        vibe = sanitize_vibe_prompt(request.POST.get("vibe_prompt", portfolio.vibe_prompt))
        generate_and_save_portfolio_config(portfolio.pk, pdf_bytes, vibe)
        messages.success(request, "Portfolio updated from your PDF.")
    except (GenerationLimitError, PortfolioGenerationError) as exc:
        messages.error(request, str(exc))
    return redirect("preview", portfolio_id=portfolio.pk)
