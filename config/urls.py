"""Root URL configuration for the main Veloce platform host."""

from django.contrib import admin
from django.http import HttpRequest, JsonResponse
from django.urls import path
from django.conf import settings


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
]
