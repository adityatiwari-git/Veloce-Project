"""Business logic helpers for subdomain routing and safe portfolio rendering."""

import re
from typing import Any
from urllib.parse import urlsplit

from apps.portfolios.models import RESERVED_SLUGS, SLUG_PATTERN

THEME_TEMPLATES: dict[str, str] = {
    "minimal": "themes/minimal.html",
    "bento": "themes/bento.html",
    "editorial": "themes/editorial.html",
    "researcher": "themes/researcher.html",
}

_MAX_URL_LENGTH = 2048
_UNSAFE_URL_CHARS_RE = re.compile(r"[\x00-\x20\x7f\\]")


def get_theme_template(theme: str) -> str:
    """Return the Django template path for a portfolio theme name."""
    return THEME_TEMPLATES.get(theme, "themes/minimal.html")


def extract_subdomain_slug(host: str, base_domain: str) -> str | None:
    """Return a valid tenant subdomain slug from an HTTP Host header, or None."""
    if not isinstance(host, str) or not isinstance(base_domain, str):
        return None
    clean_host = host.split(":", 1)[0].strip().lower().rstrip(".")
    clean_base = base_domain.strip().lower().rstrip(".")
    if not clean_host or not clean_base or clean_host in {"localhost", "127.0.0.1", clean_base}:
        return None
    suffix = f".{clean_base}"
    if not clean_host.endswith(suffix):
        return None
    slug = clean_host[: -len(suffix)]
    if not slug or "." in slug or slug in RESERVED_SLUGS or not SLUG_PATTERN.match(slug):
        return None
    return slug


def filter_https_url(raw_url: Any) -> str | None:
    """Return a trimmed URL only when it uses safe https syntax without userinfo."""
    if not isinstance(raw_url, str):
        return None
    url = raw_url.strip()
    if not url or len(url) > _MAX_URL_LENGTH or _UNSAFE_URL_CHARS_RE.search(url):
        return None
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        _ = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() != "https" or parsed.username is not None or parsed.password is not None:
        return None
    if not host or host in {".", ".."} or "." not in host:
        return None
    return url


def _clean_text_field(value: Any) -> str:
    """Return a stripped string representation for safe display fields."""
    return value.strip() if isinstance(value, str) else ""


def _safe_str_list(raw_items: Any) -> list[str]:
    """Coerce optional list fields so templates never iterate strings char-by-char."""
    if not isinstance(raw_items, list):
        return []
    return [item.strip() for item in raw_items if isinstance(item, str) and item.strip()]


def sanitize_links(raw_links: Any) -> list[dict[str, str]]:
    """Keep only link entries whose URL passes strict https validation."""
    if not isinstance(raw_links, list):
        return []
    safe_links: list[dict[str, str]] = []
    for item in raw_links:
        if not isinstance(item, dict):
            continue
        url = filter_https_url(item.get("url"))
        if not url:
            continue
        label = _clean_text_field(item.get("label")) or (urlsplit(url).hostname or url)
        safe_links.append({"label": label, "url": url})
    return safe_links


def sanitize_projects(raw_projects: Any) -> list[dict[str, Any]]:
    """Copy project entries while dropping unsafe or non-https project URLs."""
    if not isinstance(raw_projects, list):
        return []
    safe_projects: list[dict[str, Any]] = []
    for item in raw_projects:
        if not isinstance(item, dict):
            continue
        project = dict(item)
        project["title"] = _clean_text_field(item.get("title") or item.get("name"))
        project["url"] = filter_https_url(item.get("url"))
        safe_projects.append(project)
    return safe_projects


def sanitize_publications(raw_pubs: Any) -> list[dict[str, Any]]:
    """Copy publication entries while keeping only https publication URLs."""
    if not isinstance(raw_pubs, list):
        return []
    safe_pubs: list[dict[str, Any]] = []
    for item in raw_pubs:
        if not isinstance(item, dict):
            continue
        pub = dict(item)
        pub["url"] = filter_https_url(item.get("url"))
        safe_pubs.append(pub)
    return safe_pubs


def sanitize_education(raw_edu: Any) -> list[dict[str, str]]:
    """Normalize education items into dictionaries so templates never show raw dicts."""
    if not isinstance(raw_edu, list):
        return []
    items: list[dict[str, str]] = []
    for entry in raw_edu:
        if isinstance(entry, str) and entry.strip():
            items.append({"degree": entry.strip(), "institution": "", "period": ""})
        elif isinstance(entry, dict):
            items.append(
                {
                    "degree": _clean_text_field(entry.get("degree")),
                    "institution": _clean_text_field(entry.get("institution")),
                    "period": _clean_text_field(entry.get("period")),
                }
            )
    return items


def sanitize_experience(raw_exp: Any) -> list[dict[str, str]]:
    """Normalize experience items into safe dictionaries."""
    if not isinstance(raw_exp, list):
        return []
    return [
        {
            "role": _clean_text_field(item.get("role")),
            "company": _clean_text_field(item.get("company")),
            "period": _clean_text_field(item.get("period")),
            "summary": _clean_text_field(item.get("summary")),
        }
        for item in raw_exp
        if isinstance(item, dict)
    ]


def sanitize_site_data(raw_site: Any) -> dict[str, Any]:
    """Return a copy of site_json with unsafe URLs removed and safe template fields."""
    from apps.portfolios.design_tokens import resolve_design_vars, sanitize_design_options
    from apps.portfolios.schemas import sanitize_email, sanitize_orcid

    data = raw_site if isinstance(raw_site, dict) else {}
    display_name = _clean_text_field(data.get("name")) or "Portfolio"
    site: dict[str, Any] = dict(data)
    site["name"] = _clean_text_field(data.get("name"))
    site["display_name"] = display_name
    site["initial"] = display_name[0].upper()
    site["email"] = sanitize_email(data.get("email"))
    site["orcid_url"] = sanitize_orcid(data.get("orcid_url")) or None
    site["links"] = sanitize_links(data.get("links"))
    site["experience"] = sanitize_experience(data.get("experience"))
    site["projects"] = sanitize_projects(data.get("projects"))
    site["education"] = sanitize_education(data.get("education"))
    site["publications"] = sanitize_publications(data.get("publications"))
    site["skills"] = _safe_str_list(data.get("skills"))
    site["coursework"] = _safe_str_list(data.get("coursework"))
    site["design"] = sanitize_design_options(data.get("design"))
    site["design_vars"] = resolve_design_vars(site["design"])
    return site


class GenerationLimitError(Exception):
    """Raised when a portfolio has exhausted its free AI generation cap."""


def _reserve_generation_slot(portfolio_id: int) -> Any:
    """Reserve a generation slot and return the current content revision."""
    from django.conf import settings
    from django.db import transaction
    from django.db.models import F

    from apps.portfolios.models import Portfolio

    with transaction.atomic():
        portfolio = Portfolio.objects.select_for_update().filter(pk=portfolio_id).only("status", "generation_count", "updated_at").first()
        if portfolio is None:
            raise GenerationLimitError("Portfolio no longer exists.")
        if portfolio.status == Portfolio.Status.SUSPENDED:
            raise GenerationLimitError("Suspended portfolios cannot be regenerated.")
        updated = Portfolio.objects.filter(pk=portfolio_id, generation_count__lt=settings.MAX_FREE_GENERATIONS).update(
            generation_count=F("generation_count") + 1,
        )
        if not updated:
            raise GenerationLimitError(f"Free generation limit ({settings.MAX_FREE_GENERATIONS}) reached. Edit text inline instead.")
        return portfolio.updated_at


def _release_generation_slot(portfolio_id: int) -> None:
    """Roll back a reserved generation slot when AI extraction fails."""
    from django.db.models import F

    from apps.portfolios.models import Portfolio

    Portfolio.objects.filter(pk=portfolio_id, generation_count__gt=0).update(
        generation_count=F("generation_count") - 1
    )


def generate_and_save_portfolio_config(
    portfolio_id: int, pdf_bytes: bytes, vibe_prompt: str
) -> Any:
    """Reserve a slot atomically, run Gemini, and preserve existing design choices."""
    from django.db import transaction

    from apps.portfolios.ai_service import PortfolioGenerationError, extract_resume_to_config
    from apps.portfolios.analytics import record_event
    from apps.portfolios.design_tokens import sanitize_design_options
    from apps.portfolios.models import Portfolio
    from apps.portfolios.validators import sanitize_vibe_prompt

    cleaned_vibe = sanitize_vibe_prompt(vibe_prompt)
    revision = _reserve_generation_slot(portfolio_id)
    try:
        config = extract_resume_to_config(pdf_bytes, cleaned_vibe)
        with transaction.atomic():
            locked = Portfolio.objects.select_for_update().filter(pk=portfolio_id).first()
            if locked is None or locked.status == Portfolio.Status.SUSPENDED:
                raise GenerationLimitError("Portfolio is no longer available for regeneration.")
            if locked.updated_at != revision:
                raise GenerationLimitError("Portfolio changed during extraction. Your newer edits were kept.")
            payload = config.model_dump()
            previous = locked.site_json if isinstance(locked.site_json, dict) else {}
            payload["design"] = sanitize_design_options(previous.get("design"))
            locked.site_json, locked.vibe_prompt = payload, cleaned_vibe
            locked.save(update_fields=["site_json", "vibe_prompt", "updated_at"])
    except (PortfolioGenerationError, GenerationLimitError):
        _release_generation_slot(portfolio_id)
        record_event("ai_failed", metadata={"portfolio_id": portfolio_id})
        raise
    record_event("ai_generated", user=locked.owner, portfolio=locked)
    return locked
