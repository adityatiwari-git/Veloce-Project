"""Unit tests for PDF validation, generation caps, URL filtering, and rate limits."""

from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, override_settings

from apps.portfolios.ai_service import PortfolioGenerationError
from apps.portfolios.models import Portfolio
from apps.portfolios.rate_limit import get_client_key, is_rate_limited, rate_limit_response
from apps.portfolios.schemas import SiteConfig
from apps.portfolios.services import (
    GenerationLimitError,
    generate_and_save_portfolio_config,
    sanitize_site_data,
)
from apps.portfolios.validators import MAX_PDF_BYTES, sanitize_vibe_prompt, validate_pdf_upload

User = get_user_model()


class PdfValidationTests(TestCase):
    """Tests covering strict PDF extension, MIME, size, and header checks."""

    def test_valid_pdf_returns_raw_bytes(self) -> None:
        """Accept a small valid PDF with %PDF- magic header."""
        upload = SimpleUploadedFile("resume.pdf", b"%PDF-1.7\nhello", content_type="application/pdf")
        self.assertEqual(validate_pdf_upload(upload), b"%PDF-1.7\nhello")

    def test_spoofed_header_rejected(self) -> None:
        """Reject files claiming to be PDF without the %PDF- header."""
        upload = SimpleUploadedFile("fake.pdf", b"<html>nope</html>", content_type="application/pdf")
        with self.assertRaises(ValidationError):
            validate_pdf_upload(upload)

    def test_wrong_extension_and_mime_rejected(self) -> None:
        """Reject non-.pdf extensions and non-application/pdf content types."""
        bad_ext = SimpleUploadedFile("resume.docx", b"%PDF-1.4", content_type="application/pdf")
        bad_mime = SimpleUploadedFile("resume.pdf", b"%PDF-1.4", content_type="text/plain")
        for upload in (bad_ext, bad_mime):
            with self.subTest(name=upload.name):
                with self.assertRaises(ValidationError):
                    validate_pdf_upload(upload)

    def test_oversized_pdf_rejected(self) -> None:
        """Reject PDFs larger than 5 MB."""
        oversized = b"%PDF-" + (b"0" * MAX_PDF_BYTES)
        upload = SimpleUploadedFile("big.pdf", oversized, content_type="application/pdf")
        with self.assertRaises(ValidationError):
            validate_pdf_upload(upload)

    def test_vibe_prompt_is_capped_at_400_chars(self) -> None:
        """Trim HTML and cap vibe_prompt at 400 characters."""
        prompt = sanitize_vibe_prompt("<b>" + ("x" * 500) + "</b>")
        self.assertEqual(len(prompt), 400)


class GenerationCapAndSafetyTests(TestCase):
    """Tests covering atomic generation cap enforcement, nested URLs, and rate limits."""

    def setUp(self) -> None:
        """Create a test user, portfolio, and clear cache before each test."""
        cache.clear()
        self.user = User.objects.create_user(username="cap-user", password="pw")
        self.portfolio = Portfolio.objects.create(owner=self.user, slug="cap-site")

    @override_settings(MAX_FREE_GENERATIONS=2)
    @patch("apps.portfolios.ai_service.extract_resume_to_config")
    def test_atomic_generation_cap_blocks_third_attempt(self, mock_extract: MagicMock) -> None:
        """Allow MAX_FREE_GENERATIONS calls and block the next without calling Gemini."""
        mock_extract.return_value = SiteConfig(name="Demo")
        generate_and_save_portfolio_config(self.portfolio.pk, b"%PDF-1.4", "clean")
        generate_and_save_portfolio_config(self.portfolio.pk, b"%PDF-1.4", "clean")
        with self.assertRaises(GenerationLimitError):
            generate_and_save_portfolio_config(self.portfolio.pk, b"%PDF-1.4", "clean")
        self.portfolio.refresh_from_db()
        self.assertEqual(self.portfolio.generation_count, 2)
        self.assertEqual(mock_extract.call_count, 2)

    @override_settings(MAX_FREE_GENERATIONS=2)
    @patch("apps.portfolios.ai_service.extract_resume_to_config")
    def test_failed_generation_does_not_increment_count(self, mock_extract: MagicMock) -> None:
        """Keep generation_count unchanged when Gemini raises an error."""
        mock_extract.side_effect = PortfolioGenerationError("timeout")
        with self.assertRaises(PortfolioGenerationError):
            generate_and_save_portfolio_config(self.portfolio.pk, b"%PDF-1.4", "clean")
        self.portfolio.refresh_from_db()
        self.assertEqual(self.portfolio.generation_count, 0)

    def test_nested_url_sanitization_drops_unsafe_urls(self) -> None:
        """Drop non-https URLs across orcid_url, links, projects, and publications."""
        cleaned = sanitize_site_data(
            {
                "orcid_url": "javascript:alert(1)",
                "links": [{"label": "Bad", "url": "http://bad.example"}],
                "projects": [{"title": "P", "url": "data:text/html,hi"}],
                "publications": [
                    {"title": "Good", "url": "https://doi.org/10.1/ok"},
                    {"title": "Bad", "url": "//evil.example/x"},
                ],
            }
        )
        self.assertIsNone(cleaned["orcid_url"])
        self.assertEqual(cleaned["links"], [])
        self.assertIsNone(cleaned["projects"][0]["url"])
        self.assertEqual(cleaned["publications"][0]["url"], "https://doi.org/10.1/ok")
        self.assertIsNone(cleaned["publications"][1]["url"])

    def test_cache_rate_limit_blocks_after_threshold(self) -> None:
        """Allow requests up to the limit and return 429 helper after exceeding it."""
        req = RequestFactory().get("/", REMOTE_ADDR="203.0.113.9")
        key = get_client_key(req)
        self.assertNotIn("203.0.113.9", key)
        self.assertFalse(is_rate_limited("ai", key, limit=2, window_seconds=60))
        self.assertFalse(is_rate_limited("ai", key, limit=2, window_seconds=60))
        self.assertTrue(is_rate_limited("ai", key, limit=2, window_seconds=60))
        self.assertEqual(rate_limit_response().status_code, 429)
