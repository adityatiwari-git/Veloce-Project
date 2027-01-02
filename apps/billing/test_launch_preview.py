"""Regression tests for temporary hosting before the portfolio wildcard is configured."""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from apps.billing.services import PaymentError, start_free_trial, payments_available
from apps.portfolios.models import Portfolio

@override_settings(LAUNCH_PREVIEW=True)
class LaunchPreviewTests(TestCase):
    def test_public_trial_and_checkout_are_disabled(self):
        user = get_user_model().objects.create_user(username="preview-user", password="test-password")
        portfolio = Portfolio.objects.create(owner=user, slug="preview-test")
        with self.assertRaisesRegex(PaymentError, "not enabled"):
            start_free_trial(user, portfolio)
        portfolio.refresh_from_db()
        self.assertFalse(portfolio.is_live)
        self.assertFalse(payments_available())
