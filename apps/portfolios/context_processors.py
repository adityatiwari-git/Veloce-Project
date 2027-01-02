"""Global template context derived from environment-backed Django settings."""

from typing import Any

from django.conf import settings
from django.http import HttpRequest

from apps.billing.models import format_paise_inr
from apps.billing.services import is_eligible_for_intro_30d


def _should_show_intro(user: Any, p30_intro: int, p30: int) -> bool:
    """Return True when anonymous visitors or eligible first-time buyers see the intro rate."""
    if p30_intro >= p30:
        return False
    return not (user and getattr(user, "is_authenticated", False)) or is_eligible_for_intro_30d(user)


def site_globals(request: HttpRequest) -> dict[str, Any]:
    """Expose brand, domains, pricing for all 4 plans, and intro eligibility."""
    p30, p30_intro = settings.PLAN_30D_PAISE, settings.PLAN_30D_INTRO_PAISE
    p60, p120 = settings.PLAN_60D_PAISE, settings.PLAN_120D_PAISE
    save_60, save_120 = (p30 * 2) - p60, (p30 * 4) - p120
    display_domain = getattr(settings, "DISPLAY_DOMAIN", settings.BASE_DOMAIN)
    return {
        "site_name": settings.SITE_NAME,
        "launch_preview": getattr(settings, "LAUNCH_PREVIEW", False),
        "pdf_available": bool(settings.GEMINI_API_KEY),
        "support_email": getattr(settings, "SUPPORT_EMAIL", ""),
        "account_email_enabled": getattr(settings, "ACCOUNT_EMAIL_ENABLED", False),
        "base_domain": settings.BASE_DOMAIN,
        "display_domain": display_domain,
        "is_local_domain_alias": bool(settings.DEBUG and display_domain != settings.BASE_DOMAIN),
        "main_site_url": settings.MAIN_SITE_URL,
        "plan_trial_days": settings.PLAN_TRIAL_DAYS,
        "plan_30d_paise": p30,
        "plan_30d_intro_paise": p30_intro,
        "plan_60d_paise": p60,
        "plan_120d_paise": p120,
        "plan_30d_display": format_paise_inr(p30),
        "plan_30d_intro_display": format_paise_inr(p30_intro),
        "plan_60d_display": format_paise_inr(p60),
        "plan_120d_display": format_paise_inr(p120),
        "plan_60d_savings": format_paise_inr(save_60) if save_60 > 0 else "",
        "plan_120d_savings": format_paise_inr(save_120) if save_120 > 0 else "",
        "show_intro_30d": _should_show_intro(getattr(request, "user", None), p30_intro, p30),
        "max_free_generations": settings.MAX_FREE_GENERATIONS,
    }
