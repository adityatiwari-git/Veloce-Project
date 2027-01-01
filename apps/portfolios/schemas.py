"""Pydantic v2 schema definitions and sanitization for portfolio SiteConfig JSON."""

import re
from typing import Any
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from apps.portfolios.services import filter_https_url

_SCRIPT_STYLE_RE = re.compile(r"<(?:script|style)\b[^>]*>.*?(?:</(?:script|style)\s*>|\Z)", re.I | re.S)
_HTML_TAG_RE = re.compile(r"</?[a-zA-Z!][^>]*>?")
_UNSAFE_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_WHITESPACE_RE = re.compile(r"\s+")
_ORCID_PATH_RE = re.compile(r"\A/\d{4}-\d{4}-\d{4}-\d{3}[\dX]\Z", re.I)


def clean_text(value: Any, max_len: int) -> str:
    """Strip script/style blocks, HTML tags, control/BiDi chars, and extra spaces."""
    if value is None or isinstance(value, (dict, list, bool)):
        return ""
    text = str(value)
    text = _SCRIPT_STYLE_RE.sub(" ", text)
    for _ in range(3):
        stripped = _HTML_TAG_RE.sub("", text)
        if stripped == text:
            break
        text = stripped
    text = _UNSAFE_CHARS_RE.sub("", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return text[:max_len]


def _clean_https_url(value: Any) -> str:
    """Validate an external URL via the shared https-only filter."""
    return filter_https_url(value) or ""


def sanitize_orcid(value: Any) -> str:
    """Accept only valid https://orcid.org/0000-0000-0000-000X links."""
    url = filter_https_url(value)
    if not url:
        return ""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if host not in {"orcid.org", "www.orcid.org"} or not _ORCID_PATH_RE.match(parsed.path.rstrip("/")):
        return ""
    return f"https://orcid.org{parsed.path.rstrip('/')}"


def sanitize_email(value: Any) -> str:
    """Return a valid plain address safe for literal mailto links."""
    text = clean_text(value, 120)
    if not text or any(char in text for char in "?#%&;\\"):
        return ""
    try:
        validate_email(text)
    except DjangoValidationError:
        return ""
    return text


def _clean_string_list(values: Any, max_items: int, max_len: int) -> list[str]:
    """Normalize, deduplicate, and cap a list of short text labels."""
    if not isinstance(values, list):
        return []
    seen: set[str] = set()
    result: list[str] = []
    for raw in values:
        item = clean_text(raw, max_len)
        key = item.lower()
        if item and key not in seen:
            seen.add(key)
            result.append(item)
        if len(result) >= max_items:
            break
    return result


def _coerce_dict_list(value: Any, max_items: int) -> list[Any]:
    """Guard collection validators against non-list JSON inputs and cap length."""
    return value[:max_items] if isinstance(value, list) else []


class LinkItem(BaseModel):
    """Validated external profile link using https only."""

    model_config = ConfigDict(extra="ignore")

    label: str = ""
    url: str = ""

    @field_validator("label", mode="before")
    @classmethod
    def sanitize_label(cls, value: Any) -> str:
        """Clean and cap link label text."""
        return clean_text(value, 48)

    @field_validator("url", mode="before")
    @classmethod
    def sanitize_url(cls, value: Any) -> str:
        """Enforce https-only URLs via shared filter_https_url."""
        return _clean_https_url(value)


class ExperienceItem(BaseModel):
    """Single work, internship, or lab experience entry."""

    model_config = ConfigDict(extra="ignore")

    role: str = ""
    company: str = ""
    period: str = ""
    summary: str = ""

    @field_validator("role", "company", mode="before")
    @classmethod
    def sanitize_short(cls, value: Any) -> str:
        """Clean and cap role and company names."""
        return clean_text(value, 100)

    @field_validator("period", mode="before")
    @classmethod
    def sanitize_period(cls, value: Any) -> str:
        """Clean and cap date range labels."""
        return clean_text(value, 60)

    @field_validator("summary", mode="before")
    @classmethod
    def sanitize_summary(cls, value: Any) -> str:
        """Clean and cap experience summaries."""
        return clean_text(value, 400)


class ProjectItem(BaseModel):
    """Single portfolio project entry matching theme keys."""

    model_config = ConfigDict(extra="ignore")

    title: str = ""
    description: str = ""
    url: str = ""

    @model_validator(mode="before")
    @classmethod
    def accept_name_alias(cls, data: Any) -> Any:
        """Map legacy 'name' key to 'title' when present."""
        if isinstance(data, dict) and not data.get("title") and data.get("name"):
            copied = dict(data)
            copied["title"] = copied["name"]
            return copied
        return data

    @field_validator("title", mode="before")
    @classmethod
    def sanitize_title(cls, value: Any) -> str:
        """Clean and cap project titles."""
        return clean_text(value, 100)

    @field_validator("description", mode="before")
    @classmethod
    def sanitize_description(cls, value: Any) -> str:
        """Clean and cap project descriptions."""
        return clean_text(value, 400)

    @field_validator("url", mode="before")
    @classmethod
    def sanitize_url(cls, value: Any) -> str:
        """Enforce https-only project links."""
        return _clean_https_url(value)


class EducationItem(BaseModel):
    """Single academic credential entry."""

    model_config = ConfigDict(extra="ignore")

    degree: str = ""
    institution: str = ""
    period: str = ""

    @model_validator(mode="before")
    @classmethod
    def accept_plain_string(cls, data: Any) -> Any:
        """Allow plain education strings by wrapping them as degree."""
        if isinstance(data, str):
            return {"degree": data}
        return data

    @field_validator("degree", "institution", mode="before")
    @classmethod
    def sanitize_text(cls, value: Any) -> str:
        """Clean and cap degree and institution text."""
        return clean_text(value, 120)

    @field_validator("period", mode="before")
    @classmethod
    def sanitize_period(cls, value: Any) -> str:
        """Clean and cap education period text."""
        return clean_text(value, 60)


class PublicationItem(BaseModel):
    """Optional research publication or preprint entry."""

    model_config = ConfigDict(extra="ignore")

    title: str = ""
    venue: str = ""
    year: str = ""
    url: str = ""

    @field_validator("title", mode="before")
    @classmethod
    def sanitize_title(cls, value: Any) -> str:
        """Clean and cap publication titles."""
        return clean_text(value, 200)

    @field_validator("venue", mode="before")
    @classmethod
    def sanitize_venue(cls, value: Any) -> str:
        """Clean and cap journal or conference venue names."""
        return clean_text(value, 120)

    @field_validator("year", mode="before")
    @classmethod
    def sanitize_year(cls, value: Any) -> str:
        """Clean and cap publication year text."""
        return clean_text(value, 16)

    @field_validator("url", mode="before")
    @classmethod
    def sanitize_url(cls, value: Any) -> str:
        """Enforce https-only publication links."""
        return _clean_https_url(value)


class DesignOptions(BaseModel):
    """Allowlisted theme color, surface mood, and font pairing keys."""

    model_config = ConfigDict(extra="ignore")

    accent: str = "cobalt"
    surface: str = "paper"
    font_pair: str = "modern"

    @model_validator(mode="before")
    @classmethod
    def coerce_to_allowlist(cls, data: Any) -> dict[str, str]:
        """Map any unknown or empty preset key back to a safe allowlisted default."""
        from apps.portfolios.design_tokens import sanitize_design_options

        return sanitize_design_options(data)


class SiteConfig(BaseModel):
    """Structured portfolio payload rendered inside hand-crafted Django themes."""

    model_config = ConfigDict(extra="ignore")

    name: str = ""
    headline: str = ""
    location: str = ""
    email: str = ""
    bio: str = ""
    orcid_url: str = ""
    design: DesignOptions = Field(default_factory=DesignOptions)
    links: list[LinkItem] = Field(default_factory=list)
    experience: list[ExperienceItem] = Field(default_factory=list)
    projects: list[ProjectItem] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    education: list[EducationItem] = Field(default_factory=list)
    publications: list[PublicationItem] = Field(default_factory=list)
    coursework: list[str] = Field(default_factory=list)

    @field_validator("name", "location", mode="before")
    @classmethod
    def sanitize_identity(cls, value: Any) -> str:
        """Clean and cap name and location fields."""
        return clean_text(value, 80)

    @field_validator("headline", mode="before")
    @classmethod
    def sanitize_headline(cls, value: Any) -> str:
        """Clean and cap the short headline."""
        return clean_text(value, 140)

    @field_validator("email", mode="before")
    @classmethod
    def sanitize_email(cls, value: Any) -> str:
        """Clean and cap display email text."""
        return sanitize_email(value)

    @field_validator("bio", mode="before")
    @classmethod
    def sanitize_bio(cls, value: Any) -> str:
        """Clean and cap the short bio paragraph."""
        return clean_text(value, 600)

    @field_validator("orcid_url", mode="before")
    @classmethod
    def sanitize_orcid(cls, value: Any) -> str:
        """Allow only verified https://orcid.org profile links."""
        return sanitize_orcid(value)

    @field_validator("links", "education", mode="before")
    @classmethod
    def guard_small_lists(cls, value: Any) -> list[Any]:
        """Coerce links and education fields safely to bounded lists."""
        return _coerce_dict_list(value, max_items=30)

    @field_validator("experience", "projects", "publications", mode="before")
    @classmethod
    def guard_section_lists(cls, value: Any) -> list[Any]:
        """Coerce repeating section fields safely to bounded lists."""
        return _coerce_dict_list(value, max_items=40)

    @field_validator("skills", mode="before")
    @classmethod
    def sanitize_skills(cls, value: Any) -> list[str]:
        """Deduplicate and cap skill tags."""
        return _clean_string_list(value, max_items=40, max_len=48)

    @field_validator("coursework", mode="before")
    @classmethod
    def sanitize_coursework(cls, value: Any) -> list[str]:
        """Deduplicate and cap coursework entries."""
        return _clean_string_list(value, max_items=25, max_len=80)

    @model_validator(mode="after")
    def prune_and_cap_collections(self) -> "SiteConfig":
        """Drop invalid empty links and cap repeating section lengths."""
        self.links = [link for link in self.links if link.url][:10]
        self.experience = [item for item in self.experience if item.role or item.company][:15]
        self.projects = [item for item in self.projects if item.title or item.description][:15]
        self.education = [item for item in self.education if item.degree or item.institution][:10]
        self.publications = [item for item in self.publications if item.title][:20]
        return self
