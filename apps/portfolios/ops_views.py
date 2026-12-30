"""Staff-only operational analytics views."""

from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count, Sum
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone

from apps.billing.models import PaymentOrder
from apps.portfolios.models import FunnelEvent, Portfolio, ReferralClick


def _funnel_summary() -> dict[str, int]:
    """Return event counts grouped by funnel stage name."""
    rows = FunnelEvent.objects.values("event_name").annotate(total=Count("id"))
    return {row["event_name"]: row["total"] for row in rows}


def _portfolio_status_counts() -> dict[str, int]:
    """Return live, draft, expired, and suspended portfolio counts."""
    now = timezone.now()
    live = Portfolio.objects.filter(status=Portfolio.Status.ACTIVE, expires_at__gt=now).count()
    drafts = Portfolio.objects.filter(status=Portfolio.Status.DRAFT).count()
    suspended = Portfolio.objects.filter(status=Portfolio.Status.SUSPENDED).count()
    expired = Portfolio.objects.filter(status=Portfolio.Status.EXPIRED).count()
    expired += Portfolio.objects.filter(status=Portfolio.Status.ACTIVE, expires_at__lte=now).count()
    return {"live": live, "draft": drafts, "expired": expired, "suspended": suspended}


@staff_member_required
def ops_analytics_view(request: HttpRequest) -> HttpResponse:
    """Render funnel metrics, AI failure rate, revenue, and top referrals for staff."""
    funnel = _funnel_summary()
    ai_ok = funnel.get("ai_generated", 0)
    ai_fail = funnel.get("ai_failed", 0)
    ai_total = ai_ok + ai_fail
    failure_rate = round((ai_fail / ai_total) * 100, 1) if ai_total else 0.0
    paid_paise = PaymentOrder.objects.filter(is_paid=True).aggregate(total=Sum("amount_paise"))["total"] or 0
    top_refs = list(
        ReferralClick.objects.values("slug").annotate(clicks=Count("id")).order_by("-clicks")[:10]
    )
    context = {
        "funnel": sorted(funnel.items()),
        "ai_failure_rate": failure_rate,
        "revenue_inr": f"{paid_paise / 100:.2f}",
        "counts": _portfolio_status_counts(),
        "top_refs": top_refs,
    }
    return render(request, "builder/analytics.html", context)
