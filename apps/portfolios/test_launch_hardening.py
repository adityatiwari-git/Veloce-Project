"""Commercial launch regression coverage for tenant routing and private editing."""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from apps.portfolios.models import Portfolio
from apps.portfolios.rate_limit import _extract_client_ip
from apps.portfolios.schemas import SiteConfig
from apps.portfolios.services import (GenerationLimitError, filter_https_url,
                                      generate_and_save_portfolio_config, sanitize_site_data)


@override_settings(BASE_DOMAIN="lvh.me", ALLOWED_HOSTS=["lvh.me", ".lvh.me", "testserver"],
                   MAIN_SITE_URL="http://lvh.me:8000", MAX_FREE_GENERATIONS=2)
class CommercialLaunchTests(TestCase):
    """Verify tenant boundaries, cache behavior and edited resume preservation."""

    def setUp(self):
        cache.clear()
        self.owner = get_user_model().objects.create_user(username="launch-user", password="test-password")
        self.portfolio = Portfolio.objects.create(owner=self.owner, slug="launch-site", site_json={"name": "Original"})

    @override_settings(SUPPORT_EMAIL="veloce.page@gmail.com")
    def test_business_contact_is_visible_on_public_pages(self):
        for path in ("/", "/privacy/", "/terms/"):
            with self.subTest(path=path):
                response = self.client.get(path, HTTP_HOST="lvh.me")
                self.assertContains(response, 'href="mailto:veloce.page@gmail.com"')
                self.assertContains(response, "veloce.page@gmail.com")

    def test_reserved_and_nested_hosts_never_serve_the_main_app(self):
        for host in ("admin.lvh.me", "a.b.lvh.me", "ab.lvh.me"):
            with self.subTest(host=host):
                self.assertEqual(self.client.get("/auth/login/", HTTP_HOST=host).status_code, 404)
        redirect = self.client.get("/privacy/", HTTP_HOST="www.lvh.me")
        self.assertRedirects(redirect, "http://lvh.me:8000/privacy/", fetch_redirect_response=False, status_code=301)

    def test_private_preview_and_expired_robots_are_not_cached(self):
        self.client.force_login(self.owner)
        for path in ("/dashboard/", f"/preview/{self.portfolio.pk}/", f"/preview/{self.portfolio.pk}/render/"):
            self.assertIn("no-store", self.client.get(path)["Cache-Control"])
        self.portfolio.status = Portfolio.Status.ACTIVE
        self.portfolio.expires_at = timezone.now() - timedelta(seconds=1)
        self.portfolio.save()
        response = self.client.get("/robots.txt", HTTP_HOST="launch-site.lvh.me")
        self.assertContains(response, "Disallow: /")
        self.assertIn("no-store", response["Cache-Control"])

    def test_manual_research_fields_and_clean_name(self):
        self.portfolio.delete()
        self.client.force_login(self.owner)
        data = {"mode": "manual", "slug": "new-research", "theme": "researcher",
                "manual_name": "<script>hidden</script>", "manual_orcid_url": "https://orcid.org/0000-0000-0000-0001",
                "manual_coursework": "Genomics, Statistics", "publication_title": "Paper A",
                "publication_venue": "Journal A", "publication_year": "2027", "publication_url": "https://doi.org/10.1/a"}
        self.assertEqual(self.client.post("/create/", data).status_code, 200)
        self.assertFalse(Portfolio.objects.filter(slug="new-research").exists())
        data["manual_name"] = "Researcher"
        self.assertEqual(self.client.post("/create/", data).status_code, 302)
        site = Portfolio.objects.get(slug="new-research").site_json
        self.assertEqual(site["coursework"], ["Genomics", "Statistics"])
        self.assertEqual(site["publications"][0]["title"], "Paper A")
        self.assertTrue(site["orcid_url"].startswith("https://orcid.org/"))

    @patch("apps.portfolios.ai_service.extract_resume_to_config")
    def test_generation_never_overwrites_newer_edits(self, extract):
        def edit_during_request(*args, **kwargs):
            row = Portfolio.objects.get(pk=self.portfolio.pk)
            row.site_json = {"name": "Newest edit"}
            row.save(update_fields=["site_json", "updated_at"])
            return SiteConfig(name="Stale output")

        extract.side_effect = edit_during_request
        with self.assertRaises(GenerationLimitError):
            generate_and_save_portfolio_config(self.portfolio.pk, b"%PDF-1.4", "clean")
        self.portfolio.refresh_from_db()
        self.assertEqual(self.portfolio.site_json["name"], "Newest edit")
        self.assertEqual(self.portfolio.generation_count, 0)

    def test_legacy_contact_links_and_userinfo_are_sanitized(self):
        self.assertIsNone(filter_https_url("https://@evil.example"))
        site = sanitize_site_data({"email": "person@example.com?body=bad", "orcid_url": "https://evil.example/0000-0000-0000-0001"})
        self.assertEqual(site["email"], "")
        self.assertIsNone(site["orcid_url"])

    @override_settings(TRUSTED_PROXY_COUNT=2)
    def test_short_proxy_chain_does_not_trust_spoofed_single_hop(self):
        req = RequestFactory().get("/", REMOTE_ADDR="203.0.113.10", HTTP_X_FORWARDED_FOR="198.51.100.1")
        self.assertEqual(_extract_client_ip(req), "203.0.113.10")
