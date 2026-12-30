"""Unit tests covering all four portfolio themes and extended demo seeding."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.portfolios.models import Portfolio

User = get_user_model()


@override_settings(
    BASE_DOMAIN="lvh.me",
    SITE_NAME="Veloce",
    MAIN_SITE_URL="http://lvh.me:8000",
    ALLOWED_HOSTS=["lvh.me", ".lvh.me", "localhost", "127.0.0.1", "testserver"],
)
class ThemeRenderingTests(TestCase):
    """Tests ensuring all 4 themes render safely with footer and XSS protection."""

    def setUp(self) -> None:
        """Create a test user for theme rendering checks."""
        self.user = User.objects.create_user(username="theme-owner", password="pw")

    def test_all_themes_render_full_data_safely(self) -> None:
        """Render all 4 themes with footer, escaped scripts, and stripped unsafe URLs."""
        future = timezone.now() + timedelta(days=10)
        full_data = {
            "name": "<script>alert(1)</script>Rina",
            "headline": "Researcher",
            "bio": "Builds reliable tools.",
            "orcid_url": "https://orcid.org/0000-0002-1825-0097",
            "links": [{"label": "Bad", "url": "javascript:alert(1)"}, {"label": "Good", "url": "https://github.com/rina"}],
            "publications": [{"title": "Paper X", "venue": "Preprint", "year": "2026", "url": "https://doi.org/10.1/x"}],
            "projects": [{"title": "Tool", "description": "Short note.", "url": "javascript:bad"}],
            "coursework": ["ML"],
            "skills": ["Python"],
        }
        for theme in Portfolio.Theme.values:
            with self.subTest(theme=theme):
                slug = f"full-{theme}"
                Portfolio.objects.create(owner=self.user, slug=slug, theme=theme, status=Portfolio.Status.ACTIVE, expires_at=future, site_json=full_data)
                res = self.client.get("/", HTTP_HOST=f"{slug}.lvh.me:8000")
                self.assertEqual(res.status_code, 200)
                self.assertContains(res, f"http://lvh.me:8000/?ref={slug}")
                self.assertNotContains(res, "<script>alert(1)</script>")
                self.assertNotContains(res, "javascript:")

    def test_all_themes_render_sparse_data_safely(self) -> None:
        """Render sparse portfolios cleanly and hide empty Researcher sections."""
        future = timezone.now() + timedelta(days=10)
        for theme in Portfolio.Theme.values:
            with self.subTest(theme=theme):
                slug = f"sparse-{theme}"
                Portfolio.objects.create(owner=self.user, slug=slug, theme=theme, status=Portfolio.Status.ACTIVE, expires_at=future, site_json={"name": "Solo"})
                res = self.client.get("/", HTTP_HOST=f"{slug}.lvh.me:8000")
                self.assertEqual(res.status_code, 200)
                self.assertContains(res, "Solo")
                self.assertContains(res, f"?ref={slug}")
                if theme == Portfolio.Theme.RESEARCHER:
                    self.assertNotContains(res, "Publications")
                    self.assertNotContains(res, "Coursework")

    @override_settings(DEBUG=True, BASE_DOMAIN="lvh.me")
    def test_seed_command_creates_all_six_demo_slugs(self) -> None:
        """Seed all six demo portfolios idempotently without removing existing ones."""
        call_command("seed_demo_portfolios")
        call_command("seed_demo_portfolios")
        slugs = ["demo-live", "demo-expired", "demo-suspended", "demo-bento", "demo-editorial", "demo-researcher"]
        self.assertEqual(Portfolio.objects.filter(slug__in=slugs).count(), 6)
