"""Strict upload and prompt validators for portfolio generation."""

from typing import Any

from django.core.exceptions import ValidationError

from apps.portfolios.schemas import clean_text

MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_VIBE_PROMPT_LEN = 400
PDF_MAGIC_PREFIX = b"%PDF-"


def _read_bounded_bytes(uploaded_file: Any, max_bytes: int) -> bytes:
    """Read upload bytes in memory while enforcing a hard upper byte bound."""
    if hasattr(uploaded_file, "seek"):
        uploaded_file.seek(0)
    data = uploaded_file.read(max_bytes + 1)
    if not isinstance(data, (bytes, bytearray)):
        raise ValidationError("Could not read the uploaded file.")
    raw = bytes(data)
    if not raw:
        raise ValidationError("The uploaded PDF file is empty.")
    if len(raw) > max_bytes:
        raise ValidationError("PDF must be 5 MB or smaller.")
    return raw


def validate_pdf_upload(uploaded_file: Any) -> bytes:
    """Validate extension, MIME type, size <= 5 MB, and %PDF- header bytes."""
    if uploaded_file is None:
        raise ValidationError("Please choose a PDF file to upload.")
    name = str(getattr(uploaded_file, "name", "") or "").lower()
    if not name.endswith(".pdf"):
        raise ValidationError("Only .pdf resume files are supported.")
    content_type = str(getattr(uploaded_file, "content_type", "") or "").lower()
    if content_type != "application/pdf":
        raise ValidationError("Uploaded file must have content type application/pdf.")
    reported_size = getattr(uploaded_file, "size", None)
    if isinstance(reported_size, int) and reported_size > MAX_PDF_BYTES:
        raise ValidationError("PDF must be 5 MB or smaller.")
    raw = _read_bounded_bytes(uploaded_file, MAX_PDF_BYTES)
    if not raw.startswith(PDF_MAGIC_PREFIX):
        raise ValidationError("This file does not appear to be a valid PDF document.")
    return raw


def sanitize_vibe_prompt(raw_prompt: str | None) -> str:
    """Clean and cap the user's style prompt to 400 characters."""
    return clean_text(raw_prompt or "", MAX_VIBE_PROMPT_LEN)
