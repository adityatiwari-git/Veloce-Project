"""Tests for auth, landing, builder, dashboard, and private preview views."""

import json

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.portfolios.models import Portfolio

User = get_user_model()


@override_settings(
    BASE_DOMAIN="lvh.me",
    SITE_NAME="Veloce",
    MAIN_SITE_URL="http://lvh.me:8000",
    ALLOWED_HOSTS=["lvh.me", ".lvh.me", "localhost", "127.0.0.1", "testserver"],
)
class BuilderAndAuthTests(TestCase):
    """Integration tests covering builder, auth, ownership, and inline edit safety."""

    def setUp(self) -> None:
        """Create two test users and clear cache before each test."""
        cache.clear()
        self.owner = User.objects.create_user(username="owner-one", password="pw")
        self.other = User.objects.create_user(username="other-user", password="pw")
        self.portfolio = Portfolio.objects.create(
            owner=self.owner,
            slug="owner-site",
            site_json={"name": "Owner Name", "skills": ["Python"]},
        )

    def test_landing_saves_referral_slug_and_renders_legal_pages(self) -> None:
        """Store ?ref=<slug> in session and serve privacy, terms, and offline pages."""
        res = self.client.get("/?ref=demo-live")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.client.session.get("referred_by_slug"), "demo-live")
        for path in ("/privacy/", "/terms/", "/offline/"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_protected_routes_redirect_anonymous_users(self) -> None:
        """Redirect anonymous visitors from builder, dashboard, and preview to login."""
        for path in ("/create/", "/dashboard/", f"/preview/{self.portfolio.pk}/"):
            with self.subTest(path=path):
                res = self.client.get(path)
                self.assertEqual(res.status_code, 302)
                self.assertIn("/auth/login/", res["Location"])

    def test_slug_check_api_validates_and_checks_availability(self) -> None:
        """Require login on /api/check-slug/ and report taken, reserved, and available slugs."""
        anon = self.client.get("/api/check-slug/?slug=fresh-slug")
        self.assertEqual(anon.status_code, 401)
        self.client.force_login(self.owner)
        self.assertFalse(self.client.get("/api/check-slug/?slug=owner-site").json()["available"])
        self.assertFalse(self.client.get("/api/check-slug/?slug=admin").json()["available"])
        self.assertTrue(self.client.get("/api/check-slug/?slug=fresh-slug").json()["available"])

    def test_preview_and_edits_are_strictly_owner_only(self) -> None:
        """Return 404 when a different signed-in user accesses another user's preview."""
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(f"/preview/{self.portfolio.pk}/").status_code, 404)
        self.assertEqual(
            self.client.post(f"/preview/{self.portfolio.pk}/edit/", {"site_json": "{}"}).status_code,
            404,
        )

    def test_inline_edit_strips_html_and_unsafe_urls(self) -> None:
        """Sanitize script tags and javascript: links during inline edit saves."""
        self.client.force_login(self.owner)
        payload = json.dumps(
            {
                "name": "<script>alert(1)</script>Maya",
                "links": [
                    {"label": "Bad", "url": "javascript:alert(1)"},
                    {"label": "Good", "url": "https://github.com/maya"},
                ],
            }
        )
        res = self.client.post(f"/preview/{self.portfolio.pk}/edit/", {"site_json": payload})
        self.assertEqual(res.status_code, 200)
        self.portfolio.refresh_from_db()
        self.assertNotIn("<script>", self.portfolio.site_json["name"])
        self.assertEqual(len(self.portfolio.site_json["links"]), 1)
        self.assertEqual(self.portfolio.site_json["links"][0]["url"], "https://github.com/maya")

    def test_invalid_theme_switch_is_rejected(self) -> None:
        """Return HTTP 400 when attempting to switch to an unsupported theme."""
        self.client.force_login(self.owner)
        res = self.client.post(f"/preview/{self.portfolio.pk}/theme/", {"theme": "neon-slop"})
        self.assertEqual(res.status_code, 400)

    def test_manual_create_creates_draft_and_blocks_second_free_build(self) -> None:
        """Allow 1 portfolio on the free tier and redirect a 2nd attempt to billing."""
        fresh_user = User.objects.create_user(username="fresh-owner", password="pw")
        self.client.force_login(fresh_user)
        res = self.client.post(
            "/create/",
            {
                "mode": "manual",
                "slug": "manual-dev",
                "theme": "minimal",
                "manual_name": "Devika Rao",
                "manual_headline": "Data Analyst",
                "manual_skills": "SQL, Python",
            },
        )
        self.assertEqual(res.status_code, 302)
        created = Portfolio.objects.get(slug="manual-dev")
        self.assertEqual(created.status, Portfolio.Status.DRAFT)
        self.assertEqual(created.site_json["name"], "Devika Rao")
        self.assertIn(f"/preview/{created.pk}/", res["Location"])
        blocked = self.client.get("/create/")
        self.assertEqual(blocked.status_code, 302)
        self.assertIn(f"/billing/checkout/{created.pk}/", blocked["Location"])

    def test_logout_is_post_only(self) -> None:
        """Reject GET requests to /auth/logout/ with HTTP 405."""
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get("/auth/logout/").status_code, 405)
        self.assertEqual(self.client.post("/auth/logout/").status_code, 302)
