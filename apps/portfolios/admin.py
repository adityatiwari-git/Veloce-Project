"""Django Admin configuration for portfolios."""

from typing import Any

from django.contrib import admin, messages
from django.db import transaction
from django.db.models import QuerySet
from django.http import HttpRequest

from apps.portfolios.models import FunnelEvent, Portfolio, ReferralClick


def _extend_queryset(
    modeladmin: admin.ModelAdmin,
    request: HttpRequest,
    queryset: QuerySet[Portfolio],
    days: int,
) -> None:
    """Extend active or expired portfolios atomically and skip suspended records."""
    extended = 0
    skipped = 0
    with transaction.atomic():
        for portfolio in queryset.select_for_update():
            if portfolio.status == Portfolio.Status.SUSPENDED:
                skipped += 1
                continue
            portfolio.activate(days)
            extended += 1
    if extended:
        modeladmin.message_user(request, f"Extended {extended} portfolio(s) by {days} days.", level=messages.SUCCESS)
    if skipped:
        modeladmin.message_user(request, f"Skipped {skipped} suspended portfolio(s).", level=messages.WARNING)


@admin.register(Portfolio)
class PortfolioAdmin(admin.ModelAdmin):
    """Admin interface with search, expiry extension, and suspension."""

    list_display = (
        "slug",
        "owner",
        "status",
        "theme",
        "generation_count",
        "expires_at",
        "updated_at",
    )
    list_filter = ("status", "theme")
    list_select_related = ("owner",)
    raw_id_fields = ("owner",)
    search_fields = ("slug", "owner__username", "owner__email")
    readonly_fields = ("created_at", "updated_at")
    actions = ("extend_30_days", "extend_90_days", "suspend_portfolios")

    @admin.action(description="Extend expiry by 30 days", permissions=["change"])
    def extend_30_days(self, request: HttpRequest, queryset: QuerySet[Portfolio]) -> None:
        """Manually add 30 days to selected non-suspended portfolios."""
        _extend_queryset(self, request, queryset, days=30)

    @admin.action(description="Extend expiry by 90 days", permissions=["change"])
    def extend_90_days(self, request: HttpRequest, queryset: QuerySet[Portfolio]) -> None:
        """Manually add 90 days to selected non-suspended portfolios."""
        _extend_queryset(self, request, queryset, days=90)

    @admin.action(description="Suspend selected portfolios immediately", permissions=["change"])
    def suspend_portfolios(self, request: HttpRequest, queryset: QuerySet[Portfolio]) -> None:
        """Immediately suspend selected subdomains for abuse control."""
        count = 0
        with transaction.atomic():
            for portfolio in queryset.select_for_update():
                portfolio.suspend()
                count += 1
        self.message_user(request, f"Suspended {count} portfolio(s).", level=messages.WARNING)


class _ReadOnlyAdmin(admin.ModelAdmin):
    """Base admin class disallowing add, edit, and delete operations."""

    actions = None

    def has_add_permission(self, request: HttpRequest) -> bool:
        """Disallow creating log rows manually in Django Admin."""
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        """Disallow modifying log rows in Django Admin."""
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        """Disallow deleting audit log rows from Django Admin."""
        return False


@admin.register(ReferralClick)
class ReferralClickAdmin(_ReadOnlyAdmin):
    """Read-only view for viral footer referral click logs."""

    list_display = ("slug", "path", "created_at")
    search_fields = ("slug", "path")
    readonly_fields = ("slug", "path", "created_at")


@admin.register(FunnelEvent)
class FunnelEventAdmin(_ReadOnlyAdmin):
    """Read-only view for product funnel event tracking."""

    list_display = ("event_name", "user", "portfolio", "created_at")
    list_filter = ("event_name",)
    list_select_related = ("user", "portfolio")
    search_fields = ("event_name", "portfolio__slug", "user__username")
    readonly_fields = ("event_name", "user", "portfolio", "metadata_json", "created_at")
