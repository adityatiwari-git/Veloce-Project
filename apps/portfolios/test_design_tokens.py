"""Unit tests for allowlisted design tokens and the studio design endpoint."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.portfolios.design_tokens import resolve_design_vars, sanitize_design_options
from apps.portfolios.models import Portfolio
from apps.portfolios.schemas import SiteConfig

User = get_user_model()


@override_settings(
    BASE_DOMAIN="lvh.me",
    SITE_NAME="Veloce",
    MAIN_SITE_URL="http://lvh.me:8000",
    ALLOWED_HOSTS=["lvh.me", ".lvh.me", "localhost", "127.0.0.1", "testserver"],
)
class DesignCustomizationTests(TestCase):
    """Tests covering safe color, surface, and font customization."""

    def setUp(self) -> None:
        """Create two test users and a portfolio for studio design tests."""
        self.owner = User.objects.create_user(username="design-owner", password="pw")
        self.other = User.objects.create_user(username="design-other", password="pw")
        self.portfolio = Portfolio.objects.create(
            owner=self.owner,
            slug="styled-dev",
            status=Portfolio.Status.ACTIVE,
            expires_at=timezone.now() + timedelta(days=10),
            site_json={"name": "Aarav Shah"},
        )

    def test_unknown_or_injected_design_keys_fall_back_safely(self) -> None:
        """Reject arbitrary CSS strings and coerce unknown tokens to defaults."""
        safe = sanitize_design_options({"accent": "red;}body{display:none", "surface": "neon", "font_pair": "comic"})
        self.assertEqual(safe, {"accent": "cobalt", "surface": "paper", "font_pair": "modern"})
        cfg = SiteConfig.model_validate({"name": "Test", "design": {"accent": "terracotta", "surface": "midnight"}})
        self.assertEqual(cfg.design.accent, "terracotta")
        self.assertEqual(cfg.design.surface, "midnight")

    def test_midnight_surface_resolves_dark_palette(self) -> None:
        """Switch background and accent contrast automatically for Midnight surface."""
        tokens = resolve_design_vars({"accent": "emerald", "surface": "midnight", "font_pair": "editorial"})
        self.assertEqual(tokens["bg"], "#0b1220")
        self.assertEqual(tokens["is_dark"], "true")
        self.assertEqual(tokens["accent_hex"], "#34d399")

    def test_design_endpoint_updates_tokens_and_renders_on_subdomain(self) -> None:
        """Allow owners to persist design presets and block other users."""
        self.client.force_login(self.other)
        blocked = self.client.post(f"/preview/{self.portfolio.pk}/design/", {"accent": "emerald"})
        self.assertEqual(blocked.status_code, 404)
        self.client.force_login(self.owner)
        res = self.client.post(
            f"/preview/{self.portfolio.pk}/design/",
            {"theme": "bento", "accent": "terracotta", "surface": "midnight", "font_pair": "editorial"},
        )
        self.assertEqual(res.status_code, 200)
        page = self.client.get("/", HTTP_HOST="styled-dev.lvh.me:8000")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'data-surface="midnight"')
        self.assertContains(page, 'data-accent="terracotta"')
        self.assertContains(page, 'data-font="editorial"')
