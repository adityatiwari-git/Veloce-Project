"""Root URL configuration for the main Veloce platform host."""

from django.conf import settings
from django.contrib import admin
from django.http import HttpRequest, JsonResponse
from django.urls import path

from apps.billing import views as billing_views
from apps.portfolios import auth_views, builder_views, ops_views


def health_check(request: HttpRequest) -> JsonResponse:
    """Return a minimal JSON health response for uptime checks."""
    return JsonResponse(
        {
            "status": "ok",
            "site_name": settings.SITE_NAME,
            "base_domain": settings.BASE_DOMAIN,
        }
    )


urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", health_check, name="health_check"),
    path("", builder_views.landing_view, name="landing"),
    path("privacy/", builder_views.privacy_view, name="privacy"),
    path("terms/", builder_views.terms_view, name="terms"),
    path("offline/", builder_views.offline_view, name="offline"),
    path("auth/signup/", auth_views.signup_view, name="signup"),
    path("auth/login/", auth_views.login_view, name="login"),
    path("auth/logout/", auth_views.logout_view, name="logout"),
    path("create/", builder_views.create_portfolio_view, name="create_portfolio"),
    path("api/check-slug/", builder_views.check_slug_api, name="check_slug_api"),
    path("dashboard/", builder_views.dashboard_view, name="dashboard"),
    path("portfolio/<int:portfolio_id>/delete/", builder_views.delete_portfolio_view, name="delete_portfolio"),
    path("preview/<int:portfolio_id>/", builder_views.preview_view, name="preview"),
    path("preview/<int:portfolio_id>/render/", builder_views.preview_render_view, name="preview_render"),
    path("preview/<int:portfolio_id>/theme/", builder_views.switch_theme_view, name="switch_theme"),
    path("preview/<int:portfolio_id>/edit/", builder_views.edit_inline_view, name="edit_inline"),
    path("preview/<int:portfolio_id>/regenerate/", builder_views.regenerate_portfolio_view, name="regenerate"),
    path("billing/checkout/<int:portfolio_id>/", billing_views.checkout_view, name="billing_checkout"),
    path("billing/dev-complete/<int:portfolio_id>/", billing_views.dev_complete_view, name="billing_dev_complete"),
    path("billing/verify/", billing_views.verify_payment_view, name="billing_verify"),
    path("billing/webhook/", billing_views.webhook_view, name="billing_webhook"),
    path("billing/history/", billing_views.history_view, name="billing_history"),
    path("ops/analytics/", ops_views.ops_analytics_view, name="ops_analytics"),
]
