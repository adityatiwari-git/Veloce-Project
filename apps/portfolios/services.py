"""Business logic helpers for subdomain routing and safe portfolio rendering."""

from typing import Any
from urllib.parse import urlparse

from apps.portfolios.models import RESERVED_SLUGS

THEME_TEMPLATES: dict[str, str] = {
    "minimal": "themes/minimal.html",
    "bento": "themes/bento.html",
    "editorial": "themes/editorial.html",
    "researcher": "themes/researcher.html",
}


def get_theme_template(theme: str) -> str:
    """Return the Django template path for a portfolio theme name."""
    return THEME_TEMPLATES.get(theme, "themes/minimal.html")


def extract_subdomain_slug(host: str, base_domain: str) -> str | None:
    """Return a valid tenant subdomain slug from an HTTP Host header, or None."""
    clean_host = host.split(":", 1)[0].strip().lower().rstrip(".")
    clean_base = base_domain.strip().lower().rstrip(".")
    if not clean_host or not clean_base:
        return None
    if clean_host in {"localhost", "127.0.0.1", clean_base}:
        return None
    suffix = f".{clean_base}"
    if not clean_host.endswith(suffix):
        return None
    slug = clean_host[: -len(suffix)]
    if not slug or "." in slug or slug in RESERVED_SLUGS:
        return None
    return slug


def filter_https_url(raw_url: Any) -> str | None:
    """Return a trimmed URL only when it uses https with a non-empty host."""
    if not isinstance(raw_url, str):
        return None
    url = raw_url.strip()
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        return None
    return url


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
        label = str(item.get("label") or "").strip() or urlparse(url).netloc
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


def sanitize_site_data(raw_site: Any) -> dict[str, Any]:
    """Return a copy of site_json with unsafe external URLs removed."""
    if not isinstance(raw_site, dict):
        return {}
    site = dict(raw_site)
    site["orcid_url"] = filter_https_url(raw_site.get("orcid_url"))
    site["links"] = sanitize_links(raw_site.get("links"))
    site["projects"] = sanitize_projects(raw_site.get("projects"))
    site["publications"] = sanitize_publications(raw_site.get("publications"))
    return site


class GenerationLimitError(Exception):
    """Raised when a portfolio has exhausted its free AI generation cap."""


def _assert_generation_available(portfolio_id: int) -> None:
    """Verify under a row lock that the portfolio still has free generations left."""
    from django.conf import settings
    from django.db import transaction

    from apps.portfolios.models import Portfolio

    with transaction.atomic():
        locked = Portfolio.objects.select_for_update().get(pk=portfolio_id)
        if locked.generation_count >= settings.MAX_FREE_GENERATIONS:
            raise GenerationLimitError(
                f"Free generation limit ({settings.MAX_FREE_GENERATIONS}) reached. Edit text inline instead."
            )


def generate_and_save_portfolio_config(
    portfolio_id: int, pdf_bytes: bytes, vibe_prompt: str
) -> Any:
    """Run Gemini outside the lock and atomically increment generation_count on success."""
    from django.conf import settings
    from django.db import transaction
    from apps.portfolios.ai_service import PortfolioGenerationError, extract_resume_to_config
    from apps.portfolios.analytics import record_event
    from apps.portfolios.models import Portfolio
    from apps.portfolios.validators import sanitize_vibe_prompt

    cleaned_vibe = sanitize_vibe_prompt(vibe_prompt)
    _assert_generation_available(portfolio_id)
    try:
        config = extract_resume_to_config(pdf_bytes, cleaned_vibe)
    except PortfolioGenerationError:
        record_event("ai_failed", metadata={"portfolio_id": portfolio_id})
        raise
    with transaction.atomic():
        locked = Portfolio.objects.select_for_update().get(pk=portfolio_id)
        if locked.generation_count >= settings.MAX_FREE_GENERATIONS:
            raise GenerationLimitError(f"Free limit ({settings.MAX_FREE_GENERATIONS}) reached.")
        locked.site_json, locked.vibe_prompt = config.model_dump(), cleaned_vibe
        locked.generation_count += 1
        locked.save(update_fields=["site_json", "vibe_prompt", "generation_count", "updated_at"])
        record_event("ai_generated", user=locked.owner, portfolio=locked)
        return locked
