"""Gemini PDF-to-SiteConfig extraction and manual portfolio config builder."""

import json
from typing import Any

from django.conf import settings
from pydantic import ValidationError

from apps.portfolios.schemas import SiteConfig, clean_text

BANNED_WORDS: tuple[str, ...] = (
    "elevate",
    "unleash",
    "delve",
    "cutting-edge",
    "seamless",
    "game-changer",
    "supercharge",
    "revolutionize",
    "crafted with passion",
    "digital presence",
    "unlock your potential",
    "empower",
    "next-level",
    "journey",
)

SYSTEM_PROMPT = (
    "You extract factual resume data into a structured JSON object matching the provided schema. "
    "Never invent metrics, degrees, employers, dates, publications, or URLs. "
    "Keep each summary or project description concise (1-2 plain sentences). "
    "Never output HTML, CSS, JavaScript, or emojis. "
    "Only include https:// URLs that explicitly appear in the input. "
    f"Avoid these words and phrases: {', '.join(BANNED_WORDS)}."
)


class PortfolioGenerationError(Exception):
    """Plain-English error raised when portfolio extraction cannot complete."""


def _build_user_prompt(
    vibe_prompt: str,
    manual_hints: dict[str, Any] | None = None,
    retry_note: str = "",
) -> str:
    """Build the user prompt combining style preference and optional manual hints."""
    cleaned_vibe = clean_text(vibe_prompt, 400)
    parts = ["Extract the resume PDF into the SiteConfig JSON schema."]
    if cleaned_vibe:
        parts.append(f"Preferred tone/focus: {cleaned_vibe}")
    if manual_hints:
        parts.append(f"User-provided hints (JSON): {json.dumps(manual_hints)}")
    if retry_note:
        parts.append(retry_note)
    return "\n".join(parts)


def _create_genai_client() -> Any:
    """Instantiate the google-genai client using settings.GEMINI_API_KEY."""
    api_key = (settings.GEMINI_API_KEY or "").strip()
    if not api_key:
        raise PortfolioGenerationError(
            "AI extraction is not configured yet. Add GEMINI_API_KEY in .env or use Manual Entry."
        )
    try:
        from google import genai
    except ImportError as exc:
        raise PortfolioGenerationError(
            "The google-genai package is missing. Install requirements.txt first."
        ) from exc
    return genai.Client(api_key=api_key)


def _request_structured_json(
    client: Any,
    model_name: str,
    pdf_bytes: bytes,
    prompt: str,
) -> str:
    """Call Gemini with in-memory PDF bytes and return raw JSON text."""
    from google.genai import types

    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        response_mime_type="application/json",
        response_schema=SiteConfig,
        temperature=0.2,
    )
    pdf_part = types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf")
    response = client.models.generate_content(
        model=model_name,
        contents=[pdf_part, prompt],
        config=config,
    )
    raw_text = getattr(response, "text", None)
    if not raw_text or not str(raw_text).strip():
        raise PortfolioGenerationError("The AI service returned an empty response. Try again.")
    return str(raw_text)


def extract_resume_to_config(
    pdf_bytes: bytes,
    vibe_prompt: str,
    manual_hints: dict[str, Any] | None = None,
) -> SiteConfig:
    """Extract in-memory PDF bytes into a validated SiteConfig with one retry."""
    if not pdf_bytes:
        raise PortfolioGenerationError("The uploaded PDF appears empty.")
    client = _create_genai_client()
    model_name = settings.GEMINI_MODEL
    retry_note = ""
    for attempt in range(2):
        prompt = _build_user_prompt(vibe_prompt, manual_hints, retry_note=retry_note)
        try:
            raw_json = _request_structured_json(client, model_name, pdf_bytes, prompt)
            return SiteConfig.model_validate_json(raw_json)
        except ValidationError:
            retry_note = "Previous output did not match the schema. Return valid JSON only."
            if attempt == 1:
                raise PortfolioGenerationError(
                    "Could not structure the resume cleanly. Try again or switch to Manual Entry."
                )
        except TimeoutError as exc:
            raise PortfolioGenerationError(
                "The AI service timed out. Please try again in a moment."
            ) from exc
        except PortfolioGenerationError:
            raise
        except Exception as exc:
            raise PortfolioGenerationError(
                "Could not process the PDF right now. Please try again or use Manual Entry."
            ) from exc
    raise PortfolioGenerationError("Could not process the PDF right now.")


def _parse_lines(raw_text: Any) -> list[str]:
    """Split comma- or newline-separated user input into non-empty strings."""
    if isinstance(raw_text, list):
        return [str(item) for item in raw_text]
    if not isinstance(raw_text, str):
        return []
    tokens = [part.strip() for part in raw_text.replace("\n", ",").split(",")]
    return [token for token in tokens if token]


def build_manual_site_config(payload: dict[str, Any]) -> SiteConfig:
    """Build a validated SiteConfig from manual form input without Gemini."""
    data = {
        "name": payload.get("name", ""),
        "headline": payload.get("headline", ""),
        "location": payload.get("location", ""),
        "email": payload.get("email", ""),
        "bio": payload.get("bio", ""),
        "orcid_url": payload.get("orcid_url", ""),
        "links": payload.get("links", []),
        "experience": payload.get("experience", []),
        "projects": payload.get("projects", []),
        "skills": _parse_lines(payload.get("skills", [])),
        "education": payload.get("education", []),
        "publications": payload.get("publications", []),
        "coursework": _parse_lines(payload.get("coursework", [])),
    }
    return SiteConfig.model_validate(data)
