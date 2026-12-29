"""App configuration for billing."""

from django.apps import AppConfig


class BillingConfig(AppConfig):
    """Configuration class for the billing app."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.billing"
