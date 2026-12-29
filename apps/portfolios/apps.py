"""App configuration for portfolios."""

from django.apps import AppConfig


class PortfoliosConfig(AppConfig):
    """Configuration class for the portfolios app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.portfolios"
