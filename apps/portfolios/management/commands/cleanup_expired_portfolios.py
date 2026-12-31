"""Clean up expired portfolios older than 60 days while protecting billed rows."""

from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Exists, OuterRef, ProtectedError, Q
from django.utils import timezone

from apps.billing.models import PaymentOrder
from apps.portfolios.models import Portfolio

GRACE_PERIOD_DAYS = 60
BATCH_SIZE = 200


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

    def _eligible_queryset(self, cutoff: Any) -> Any:
        """Return expired candidates annotated with whether billing orders exist."""
        has_orders = PaymentOrder.objects.filter(portfolio_id=OuterRef("pk"))
        stale = (
            (Q(status=Portfolio.Status.EXPIRED) | Q(status=Portfolio.Status.ACTIVE))
            & Q(expires_at__lte=cutoff)
        )
        null_expired = Q(status=Portfolio.Status.EXPIRED, expires_at__isnull=True, updated_at__lte=cutoff)
        return Portfolio.objects.filter(stale | null_expired).annotate(has_orders=Exists(has_orders)).order_by("pk")

    def _process_candidate(self, portfolio_id: int, cutoff: Any) -> str:
        """Re-verify expiry under a lock before deleting a single unbilled portfolio."""
        with transaction.atomic():
            locked = (
                self._eligible_queryset(cutoff)
                .select_for_update(skip_locked=True)
                .filter(pk=portfolio_id)
                .first()
            )
            if locked is None:
                return "skipped"
            try:
                locked.delete()
                return "deleted"
            except ProtectedError:
                return "preserved"

    def handle(self, *args: Any, **options: Any) -> None:
        """Preview or remove expired portfolios past the 60-day grace period."""
        cutoff = timezone.now() - timedelta(days=GRACE_PERIOD_DAYS)
        apply_changes = bool(options.get("apply"))
        deleted, preserved, eligible = 0, 0, 0
        last_id = 0
        while True:
            batch = list(self._eligible_queryset(cutoff).filter(pk__gt=last_id)[:BATCH_SIZE])
            if not batch:
                break
            last_id = batch[-1].pk
            for portfolio in batch:
                eligible += 1
                if not apply_changes:
                    tag = "PROTECTED" if portfolio.has_orders else "DRY RUN"
                    self.stdout.write(f"[{tag}] {portfolio.slug}")
                    continue
                outcome = self._process_candidate(portfolio.pk, cutoff)
                if outcome == "deleted":
                    deleted += 1
                elif outcome == "preserved":
                    preserved += 1
                    self.stdout.write(f"[PROTECTED] Preserved billed portfolio {portfolio.slug}")
        if apply_changes:
            self.stdout.write(f"Cleanup complete: deleted={deleted}, preserved={preserved}")
        else:
            self.stdout.write(f"Dry run complete: eligible={eligible} (use --apply to delete)")
