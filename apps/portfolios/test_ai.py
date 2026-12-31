"""Unit tests for Pydantic SiteConfig validation and Gemini PDF extraction."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings

from apps.portfolios.ai_service import (
    PortfolioGenerationError,
    build_manual_site_config,
    extract_resume_to_config,
)
from apps.portfolios.schemas import SiteConfig


class SiteConfigSchemaTests(TestCase):
    """Tests covering sanitization, length caps, and URL safety in SiteConfig."""

    def test_strips_html_control_chars_and_filters_urls(self) -> None:
        """Remove HTML tags, control chars, and non-https URLs from nested data."""
        cfg = SiteConfig.model_validate({
            "name": "<b>Ananya</b>\x00 Rao",
            "headline": "<script>alert(1)</script>ML Engineer",
            "orcid_url": "http://orcid.org/0000-0000-0000-0001",
            "links": [
                {"label": "BadJS", "url": "javascript:alert(1)"},
                {"label": "BadHTTP", "url": "http://example.com"},
                {"label": "GitHub", "url": "https://github.com/ananya"},
            ],
            "projects": [{"name": "LegacyKey", "description": "Works fine", "url": "javascript:x"}],
            "skills": ["Python", "python", "  Django  ", ""],
            "education": ["B.Sc. Computer Science"],
            "publications": [{"title": "Paper A", "url": "https://doi.org/10.1/abc"}],
            "coursework": ["Algorithms", "algorithms", "Databases"],
        })
        self.assertEqual(cfg.name, "Ananya Rao")
        self.assertEqual(cfg.headline, "ML Engineer")
        self.assertEqual(cfg.orcid_url, "")
        self.assertEqual([l.url for l in cfg.links], ["https://github.com/ananya"])
        self.assertEqual((cfg.projects[0].title, cfg.projects[0].url), ("LegacyKey", ""))
        self.assertEqual(cfg.skills, ["Python", "Django"])
        self.assertEqual(cfg.education[0].degree, "B.Sc. Computer Science")
        self.assertEqual(cfg.coursework, ["Algorithms", "Databases"])

    def test_blocks_nested_scripts_bidi_and_fake_orcid(self) -> None:
        """Strip nested tags, BiDi override chars, and non-orcid.org ORCID URLs."""
        cfg = SiteConfig.model_validate({
            "name": "<scr<script>ipt>x</script> Riya\u202e",
            "email": "not an email",
            "orcid_url": "https://evil.example/0000-0000-0000-0001",
            "links": [{"label": "Spoof", "url": "https://github.com@evil.example/x"}],
        })
        self.assertNotIn("script", cfg.name.lower())
        self.assertNotIn("\u202e", cfg.name)
        self.assertEqual(cfg.email, "")
        self.assertEqual(cfg.orcid_url, "")
        self.assertEqual(cfg.links, [])

    def test_length_caps_and_manual_builder(self) -> None:
        """Enforce field length caps and build manual configs without an API key."""
        cfg = build_manual_site_config(
            {
                "name": "A" * 120,
                "bio": "B" * 800,
                "skills": "Python, SQL, Django\nGit",
                "coursework": "OS, Networks",
                "links": [{"label": "Portfolio", "url": "https://example.com"}],
            }
        )
        self.assertEqual(len(cfg.name), 80)
        self.assertEqual(len(cfg.bio), 600)
        self.assertEqual(cfg.skills, ["Python", "SQL", "Django", "Git"])
        self.assertEqual(cfg.coursework, ["OS", "Networks"])


class GeminiExtractionTests(TestCase):
    """Tests covering mocked Gemini PDF extraction, retry, and error paths."""

    @override_settings(GEMINI_API_KEY="")
    def test_missing_api_key_raises_plain_error(self) -> None:
        """Raise PortfolioGenerationError when GEMINI_API_KEY is missing."""
        with self.assertRaises(PortfolioGenerationError):
            extract_resume_to_config(b"%PDF-1.4 sample", "clean backend style")

    @override_settings(GEMINI_API_KEY="fake-key", GEMINI_MODEL="custom-flash-lite")
    @patch("apps.portfolios.ai_service._create_genai_client")
    @patch("apps.portfolios.ai_service._request_structured_json")
    def test_valid_parse_uses_configured_model(
        self, mock_req: MagicMock, mock_client: MagicMock
    ) -> None:
        """Pass settings.GEMINI_MODEL and validate JSON output into SiteConfig."""
        mock_client.return_value = SimpleNamespace()
        payload = {"name": "Kabir Mehta", "headline": "Backend Intern", "skills": ["Go"]}
        mock_req.return_value = json.dumps(payload)
        result = extract_resume_to_config(b"%PDF-1.4 data", "minimal")
        self.assertEqual(result.name, "Kabir Mehta")
        self.assertEqual(mock_req.call_args.args[1], "custom-flash-lite")

    @override_settings(GEMINI_API_KEY="fake-key", GEMINI_MODEL="custom-flash-lite")
    @patch("apps.portfolios.ai_service._create_genai_client")
    @patch("apps.portfolios.ai_service._request_structured_json")
    def test_validation_failure_retries_once_then_succeeds(
        self, mock_req: MagicMock, mock_client: MagicMock
    ) -> None:
        """Retry once after invalid JSON and succeed on the second response."""
        mock_client.return_value = SimpleNamespace()
        mock_req.side_effect = ["not-json", json.dumps({"name": "Retry OK"})]
        result = extract_resume_to_config(b"%PDF-1.4 data", "")
        self.assertEqual(result.name, "Retry OK")
        self.assertEqual(mock_req.call_count, 2)

    @override_settings(GEMINI_API_KEY="fake-key", GEMINI_MODEL="custom-flash-lite")
    @patch("apps.portfolios.ai_service._create_genai_client")
    @patch("apps.portfolios.ai_service._request_structured_json")
    def test_repeated_invalid_output_raises_error(
        self, mock_req: MagicMock, mock_client: MagicMock
    ) -> None:
        """Raise PortfolioGenerationError when both extraction attempts return invalid JSON."""
        mock_client.return_value = SimpleNamespace()
        mock_req.side_effect = ["{bad", "{still-bad"]
        with self.assertRaises(PortfolioGenerationError):
            extract_resume_to_config(b"%PDF-1.4 data", "")
        self.assertEqual(mock_req.call_count, 2)
