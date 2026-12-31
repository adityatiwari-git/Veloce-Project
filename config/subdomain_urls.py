"""URL configuration for public portfolio subdomains."""

from django.urls import path

from apps.portfolios.views import (
    public_portfolio_view,
    subdomain_error_400,
    subdomain_error_403,
    subdomain_error_404,
    subdomain_error_500,
    subdomain_robots_txt,
)

urlpatterns = [
    path("", public_portfolio_view, name="public_portfolio"),
    path("robots.txt", subdomain_robots_txt, name="subdomain_robots"),
]

handler400 = subdomain_error_400
handler403 = subdomain_error_403
handler404 = subdomain_error_404
handler500 = subdomain_error_500
