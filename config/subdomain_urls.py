"""URL configuration for public portfolio subdomains."""

from django.urls import path

from apps.portfolios.views import public_portfolio_view

urlpatterns = [
    path("", public_portfolio_view, name="public_portfolio"),
]
