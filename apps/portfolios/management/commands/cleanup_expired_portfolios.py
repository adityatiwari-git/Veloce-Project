"""Clean up expired portfolios older than 60 days while protecting billed rows."""

from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand
from django.db.models import ProtectedError, Q
from django.utils import timezone

from apps.portfolios.models import Portfolio

GRACE_PERIOD_DAYS = 60


class Command(BaseCommand):
    """Dry-run or apply cleanup of expired portfolios past the 60-day grace period."""

    help = "Preview or delete expired portfolios older than 60 days (dry-run by default)."

    def add_arguments(self, parser: Any) -> None:
        """Register the optional --apply flag to perform deletions."""
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Delete eligible portfolios instead of running in dry-run mode.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        """Preview or remove expired portfolios past the 60-day grace period."""
        cutoff = timezone.now() - timedelta(days=GRACE_PERIOD_DAYS)
        candidates = Portfolio.objects.filter(
            Q(status=Portfolio.Status.EXPIRED) | Q(status=Portfolio.Status.ACTIVE),
            expires_at__lte=cutoff,
        )
        apply_changes = bool(options.get("apply"))
        deleted, preserved = 0, 0
        for portfolio in candidates:
            if not apply_changes:
                self.stdout.write(f"[DRY RUN] Would evaluate {portfolio.slug}")
                continue
            try:
                portfolio.delete()
                deleted += 1
            except ProtectedError:
                preserved += 1
                self.stdout.write(f"[PROTECTED] Preserved billed portfolio {portfolio.slug}")
        if apply_changes:
            self.stdout.write(f"Cleanup complete: deleted={deleted}, preserved={preserved}")
        else:
            self.stdout.write(f"Dry run complete: eligible={candidates.count()} (use --apply to delete)")
