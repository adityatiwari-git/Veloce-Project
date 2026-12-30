"""Global template context derived from environment-backed Django settings."""

from typing import Any

from django.conf import settings
from django.http import HttpRequest


def site_globals(request: HttpRequest) -> dict[str, Any]:
    """Expose brand, domain, pricing, and limit settings to templates."""
    plan_30d_inr = settings.PLAN_30D_PAISE / 100
    plan_90d_inr = settings.PLAN_90D_PAISE / 100
    three_months_single = plan_30d_inr * 3
    savings_inr = max(0.0, three_months_single - plan_90d_inr)
    return {
        "site_name": settings.SITE_NAME,
        "base_domain": settings.BASE_DOMAIN,
        "main_site_url": settings.MAIN_SITE_URL,
        "plan_30d_paise": settings.PLAN_30D_PAISE,
        "plan_90d_paise": settings.PLAN_90D_PAISE,
        "plan_30d_display": int(plan_30d_inr) if plan_30d_inr.is_integer() else f"{plan_30d_inr:.2f}",
        "plan_90d_display": int(plan_90d_inr) if plan_90d_inr.is_integer() else f"{plan_90d_inr:.2f}",
        "plan_savings_display": int(savings_inr) if savings_inr.is_integer() else f"{savings_inr:.2f}",
        "max_free_generations": settings.MAX_FREE_GENERATIONS,
    }
