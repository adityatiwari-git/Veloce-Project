"""Business logic helpers for subdomain routing and safe portfolio rendering."""

from typing import Any
from urllib.parse import urlparse

from apps.portfolios.models import RESERVED_SLUGS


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


def sanitize_site_data(raw_site: Any) -> dict[str, Any]:
    """Return a copy of site_json with unsafe external URLs removed."""
    if not isinstance(raw_site, dict):
        return {}
    site = dict(raw_site)
    site["links"] = sanitize_links(raw_site.get("links"))
    site["projects"] = sanitize_projects(raw_site.get("projects"))
    return site
