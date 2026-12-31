"""Seed demo portfolios for testing all themes and status gates locally."""

from datetime import timedelta
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.portfolios.builder_views import build_portfolio_live_url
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
        "bio": "Final-year computer science student building APIs, data pipelines, and campus web tools.",
        "links": [
            {"label": "GitHub", "url": "https://github.com/example-rohan"},
            {"label": "LinkedIn", "url": "https://linkedin.com/in/example-rohan"},
        ],
        **_live_work_sections(),
    }


def _researcher_site_json() -> dict[str, Any]:
    """Return sample academic data for the Researcher demo portfolio."""
    return {
        "name": "Meera Iyer",
        "headline": "M.Sc. Bioinformatics Candidate",
        "location": "Bengaluru, India",
        "email": "meera.iyer@example.invalid",
        "orcid_url": "https://orcid.org/0000-0002-1825-0097",
        "bio": "Studies protein sequence clustering and lightweight reproducible workflows for wet-lab teams.",
        "links": [{"label": "GitHub", "url": "https://github.com/example-meera"}],
        "publications": [
            {"title": "Fast k-mer pruning for metagenomic bins", "venue": "BioRxiv preprint", "year": "2026", "url": "https://doi.org/10.1101/example"},
        ],
        "projects": [{"title": "SeqClean", "description": "Python CLI that trims FASTQ files and outputs QC summaries."}],
        "coursework": ["Computational Genomics", "Statistical Inference", "Algorithms"],
        "skills": ["Python", "R", "Snakemake", "Linux"],
        "education": [{"degree": "M.Sc. Bioinformatics", "institution": "IISc Bengaluru", "period": "2025 - 2027"}],
    }


def _demo_specs() -> list[dict[str, Any]]:
    """Build status, theme, design, and payload definitions for all six demo portfolios."""
    now = timezone.now()
    future = now + timedelta(days=30)
    bento_json = {**_live_site_json(), "design": {"accent": "emerald", "surface": "crisp", "font_pair": "technical"}}
    editorial_json = {**_live_site_json(), "design": {"accent": "terracotta", "surface": "paper", "font_pair": "editorial"}}
    researcher_json = {**_researcher_site_json(), "design": {"accent": "burgundy", "surface": "midnight", "font_pair": "modern"}}
    return [
        {"slug": "demo-live", "theme": Portfolio.Theme.MINIMAL, "status": Portfolio.Status.ACTIVE, "expires_at": future, "site_json": {**_live_site_json(), "design": {"accent": "cobalt", "surface": "paper", "font_pair": "modern"}}},
        {"slug": "demo-expired", "theme": Portfolio.Theme.MINIMAL, "status": Portfolio.Status.EXPIRED, "expires_at": now - timedelta(days=3), "site_json": {"name": "Expired Demo Secret Name", "bio": "Private expired content."}},
        {"slug": "demo-suspended", "theme": Portfolio.Theme.MINIMAL, "status": Portfolio.Status.SUSPENDED, "expires_at": None, "site_json": {"name": "Suspended Demo Secret Name", "bio": "Private suspended content."}},
        {"slug": "demo-bento", "theme": Portfolio.Theme.BENTO, "status": Portfolio.Status.ACTIVE, "expires_at": future, "site_json": bento_json},
        {"slug": "demo-editorial", "theme": Portfolio.Theme.EDITORIAL, "status": Portfolio.Status.ACTIVE, "expires_at": future, "site_json": editorial_json},
        {"slug": "demo-researcher", "theme": Portfolio.Theme.RESEARCHER, "status": Portfolio.Status.ACTIVE, "expires_at": future, "site_json": researcher_json},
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
    """Idempotently seed demo portfolios across all themes and status gates."""

    help = "Seed demo portfolios (DEBUG only)."

    def handle(self, *args: Any, **options: Any) -> None:
        """Create or update demo portfolios atomically when DEBUG=True."""
        if not settings.DEBUG:
            raise CommandError("seed_demo_portfolios can only run when DEBUG=True.")
        owner = _get_or_create_demo_owner()
        with transaction.atomic():
            for spec in _demo_specs():
                slug = spec["slug"]
                Portfolio.objects.update_or_create(
                    slug=slug,
                    defaults={
                        "owner": owner,
                        "status": spec["status"],
                        "theme": spec["theme"],
                        "vibe_prompt": "",
                        "generation_count": 0,
                        "expires_at": spec["expires_at"],
                        "site_json": spec["site_json"],
                    },
                )
                self.stdout.write(
                    f"Seeded {slug} ({spec['status']}/{spec['theme']}): {build_portfolio_live_url(slug)}"
                )
