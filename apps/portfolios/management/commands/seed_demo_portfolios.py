"""Seed demo portfolios for testing subdomain states during local development."""

from datetime import timedelta
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.portfolios.models import Portfolio

User = get_user_model()


def _live_work_sections() -> dict[str, Any]:
    """Return sample experience, projects, skills, and education sections."""
    return {
        "experience": [
            {
                "role": "Backend Intern",
                "company": "Kaveri Logistics",
                "period": "May 2026 - Aug 2026",
                "summary": "Cut invoice export latency from 9s to 1.4s with PostgreSQL indexes and batching.",
            },
        ],
        "projects": [
            {
                "title": "MessMenu API",
                "description": "Serves daily hostel menus to 600 students via a cached Django endpoint.",
                "url": "https://github.com/example-rohan/messmenu-api",
            },
            {
                "title": "SplitKhata CLI",
                "description": "Command-line expense tracker for roommates with monthly CSV summaries.",
            },
        ],
        "skills": ["Python", "Django", "PostgreSQL", "Docker", "Linux", "Git"],
        "education": [
            {"degree": "B.E. Computer Engineering", "institution": "Pune Institute of Technology", "period": "2023 - 2027"},
        ],
    }


def _live_site_json() -> dict[str, Any]:
    """Return realistic sample resume data for the live demo portfolio."""
    return {
        "name": "Rohan Kulkarni",
        "headline": "Backend Engineer (Python, Django, PostgreSQL)",
        "location": "Pune, India",
        "email": "rohan.kulkarni@example.invalid",
        "bio": (
            "Final-year computer science student who builds reliable APIs, "
            "data pipelines, and small web tools used by campus clubs."
        ),
        "links": [
            {"label": "GitHub", "url": "https://github.com/example-rohan"},
            {"label": "LinkedIn", "url": "https://linkedin.com/in/example-rohan"},
        ],
        **_live_work_sections(),
    }


def _demo_specs() -> list[dict[str, Any]]:
    """Build status and payload definitions for the three demo portfolios."""
    now = timezone.now()
    return [
        {
            "slug": "demo-live",
            "status": Portfolio.Status.ACTIVE,
            "expires_at": now + timedelta(days=30),
            "site_json": _live_site_json(),
        },
        {
            "slug": "demo-expired",
            "status": Portfolio.Status.EXPIRED,
            "expires_at": now - timedelta(days=3),
            "site_json": {"name": "Expired Demo Secret Name", "bio": "Private expired content."},
        },
        {
            "slug": "demo-suspended",
            "status": Portfolio.Status.SUSPENDED,
            "expires_at": None,
            "site_json": {"name": "Suspended Demo Secret Name", "bio": "Private suspended content."},
        },
    ]


def _get_or_create_demo_owner() -> Any:
    """Return the local demo user account without setting a usable password."""
    user, created = User.objects.get_or_create(
        username="demo-owner",
        defaults={"email": "demo-owner@example.invalid"},
    )
    if created:
        user.set_unusable_password()
        user.save(update_fields=["password"])
    return user


class Command(BaseCommand):
    """Idempotently seed live, expired, and suspended demo portfolios."""

    help = "Seed demo-live, demo-expired, and demo-suspended portfolios (DEBUG only)."

    def handle(self, *args: Any, **options: Any) -> None:
        """Create or update demo portfolios when running with DEBUG=True."""
        if not settings.DEBUG:
            raise CommandError("seed_demo_portfolios can only run when DEBUG=True.")
        owner = _get_or_create_demo_owner()
        for spec in _demo_specs():
            slug = spec["slug"]
            Portfolio.objects.update_or_create(
                slug=slug,
                defaults={
                    "owner": owner,
                    "status": spec["status"],
                    "theme": Portfolio.Theme.MINIMAL,
                    "expires_at": spec["expires_at"],
                    "site_json": spec["site_json"],
                },
            )
            url = f"http://{slug}.{settings.BASE_DOMAIN}:8000/"
            self.stdout.write(f"Seeded {slug} ({spec['status']}): {url}")
