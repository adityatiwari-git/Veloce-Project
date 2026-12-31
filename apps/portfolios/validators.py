"""Strict upload and prompt validators for portfolio generation."""

import re
from typing import Any

from django.core.exceptions import ValidationError

from apps.portfolios.schemas import clean_text

MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_VIBE_PROMPT_LEN = 400
_CHUNK_BYTES = 64 * 1024
_PDF_HEADER_RE = re.compile(rb"\A%PDF-[12]\.[0-7]")
_BAD_NAME_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def _read_bounded_bytes(uploaded_file: Any, max_bytes: int) -> bytes:
    """Read upload bytes in chunks while enforcing a hard bound and restoring cursor."""
    if hasattr(uploaded_file, "seek"):
        uploaded_file.seek(0)
    buffer = bytearray()
    try:
        while len(buffer) <= max_bytes:
            chunk = uploaded_file.read(min(_CHUNK_BYTES, max_bytes + 1 - len(buffer)))
            if not chunk:
                break
            if not isinstance(chunk, (bytes, bytearray)):
                raise ValidationError("Could not read the uploaded file.")
            buffer.extend(chunk)
    finally:
        if hasattr(uploaded_file, "seek"):
            uploaded_file.seek(0)
    if not buffer:
        raise ValidationError("The uploaded PDF file is empty.")
    if len(buffer) > max_bytes:
        raise ValidationError("PDF must be 5 MB or smaller.")
    return bytes(buffer)


def _validate_pdf_filename(raw_name: Any) -> None:
    """Reject missing, control-char, or non-.pdf filenames."""
    name = str(raw_name or "").strip()
    if not name or _BAD_NAME_CHARS_RE.search(name):
        raise ValidationError("Invalid PDF filename.")
    lowered = name.lower()
    if not lowered.endswith(".pdf") or not lowered[:-4].strip():
        raise ValidationError("Only .pdf resume files are supported.")


def validate_pdf_upload(uploaded_file: Any) -> bytes:
    """Validate filename, MIME type, size <= 5 MB, and PDF header bytes."""
    if uploaded_file is None:
        raise ValidationError("Please choose a PDF file to upload.")
    _validate_pdf_filename(getattr(uploaded_file, "name", ""))
    raw_ct = str(getattr(uploaded_file, "content_type", "") or "")
    mime = raw_ct.split(";", 1)[0].strip().lower()
    if mime != "application/pdf":
        raise ValidationError("Uploaded file must have content type application/pdf.")
    reported_size = getattr(uploaded_file, "size", None)
    if isinstance(reported_size, int) and not isinstance(reported_size, bool) and reported_size > MAX_PDF_BYTES:
        raise ValidationError("PDF must be 5 MB or smaller.")
    raw = _read_bounded_bytes(uploaded_file, MAX_PDF_BYTES)
    if not _PDF_HEADER_RE.match(raw):
        raise ValidationError("This file does not appear to be a valid PDF document.")
    return raw


def sanitize_vibe_prompt(raw_prompt: str | None) -> str:
    """Clean and cap the user's style prompt to 400 characters."""
    return clean_text(raw_prompt or "", MAX_VIBE_PROMPT_LEN)
