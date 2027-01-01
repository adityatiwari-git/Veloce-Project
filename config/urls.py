"""Root URL configuration for the main Veloce platform host."""

import logging
from uuid import uuid4

from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as django_auth_views
from django.core.cache import cache
from django.db import connection
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.billing import views as billing_views
from apps.portfolios import account_views, auth_views, builder_views, ops_views

logger = logging.getLogger(__name__)


@never_cache
@require_GET
def health_check(request: HttpRequest) -> JsonResponse:
    """Return health status verifying both database and shared cache connectivity."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        key = f"health:{uuid4().hex}"
        cache.set(key, "ok", timeout=10)
        if cache.get(key) != "ok":
            raise RuntimeError("Cache readiness probe failed")
        cache.delete(key)
    except Exception:
        logger.exception("Health check dependency probe failed.")
        return JsonResponse({"status": "error"}, status=503)
    return JsonResponse({"status": "ok"})


@never_cache
@require_GET
def service_worker_view(request: HttpRequest) -> HttpResponse:
    """Serve the PWA service worker from root scope with no-cache headers."""
    response = render(request, "sw.js", content_type="application/javascript; charset=utf-8")
    response["Cache-Control"] = "no-cache"
    response["Service-Worker-Allowed"] = "/"
    return response


urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", health_check, name="health_check"),
    path("sw.js", service_worker_view, name="service_worker"),
    path("", builder_views.landing_view, name="landing"),
    path("privacy/", builder_views.privacy_view, name="privacy"),
    path("terms/", builder_views.terms_view, name="terms"),
    path("offline/", builder_views.offline_view, name="offline"),
    path("auth/signup/", auth_views.signup_view, name="signup"),
    path("auth/login/", auth_views.login_view, name="login"),
    path("auth/logout/", auth_views.logout_view, name="logout"),
    path("auth/email/", account_views.account_email_view, name="account_email"),
    path("auth/email/verify/<str:token>/", account_views.verify_account_email_view, name="verify_account_email"),
    path("auth/reset/", account_views.RateLimitedPasswordResetView.as_view(), name="password_reset"),
    path("auth/reset/done/", django_auth_views.PasswordResetDoneView.as_view(), name="password_reset_done"),
    path("auth/reset/<uidb64>/<token>/", django_auth_views.PasswordResetConfirmView.as_view(), name="password_reset_confirm"),
    path("auth/reset/complete/", django_auth_views.PasswordResetCompleteView.as_view(), name="password_reset_complete"),
    path("create/", builder_views.create_portfolio_view, name="create_portfolio"),
    path("api/check-slug/", builder_views.check_slug_api, name="check_slug_api"),
    path("dashboard/", builder_views.dashboard_view, name="dashboard"),
    path("portfolio/<int:portfolio_id>/delete/", builder_views.delete_portfolio_view, name="delete_portfolio"),
    path("preview/<int:portfolio_id>/", builder_views.preview_view, name="preview"),
    path("preview/<int:portfolio_id>/render/", builder_views.preview_render_view, name="preview_render"),
    path("preview/<int:portfolio_id>/theme/", builder_views.switch_theme_view, name="switch_theme"),
    path("preview/<int:portfolio_id>/design/", builder_views.update_design_view, name="update_design"),
    path("preview/<int:portfolio_id>/edit/", builder_views.edit_inline_view, name="edit_inline"),
    path("preview/<int:portfolio_id>/regenerate/", builder_views.regenerate_portfolio_view, name="regenerate"),
    path("billing/checkout/<int:portfolio_id>/", billing_views.checkout_view, name="billing_checkout"),
    path("billing/trial/<int:portfolio_id>/", billing_views.start_trial_view, name="billing_start_trial"),
    path("billing/verify/", billing_views.verify_payment_view, name="billing_verify"),
    path("billing/webhook/", billing_views.webhook_view, name="billing_webhook"),
    path("billing/history/", billing_views.history_view, name="billing_history"),
    path("ops/analytics/", ops_views.ops_analytics_view, name="ops_analytics"),
]

if settings.ALLOW_LOCAL_DEV_PAYMENTS:
    urlpatterns.append(
        path("billing/dev-complete/<int:portfolio_id>/", billing_views.dev_complete_view, name="billing_dev_complete")
    )
