from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import signing
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.billing.services import PaymentError, create_razorpay_order
from apps.portfolios.account_views import TOKEN_SALT, VerifiedPasswordResetForm
from apps.portfolios.models import AccountEmail, Portfolio


@override_settings(ACCOUNT_EMAIL_ENABLED=True, BASE_DOMAIN="lvh.me", MAIN_SITE_URL="http://lvh.me:8000", ALLOWED_HOSTS=["lvh.me", ".lvh.me", "testserver"], DEFAULT_FROM_EMAIL="support@example.com")
class AccountRecoveryTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username="recovery", password="Strong-Test-Password123!")
        self.client.force_login(self.user)

    @patch("apps.portfolios.account_views.send_mail", return_value=1)
    def test_email_verified_only_by_post_and_link_is_single_use(self, send_mail):
        self.assertEqual(self.client.post(reverse("account_email"), {"email": "Me@Example.com", "password": "Strong-Test-Password123!"}).status_code, 302)
        send_mail.assert_called_once()
        row = AccountEmail.objects.get(user=self.user)
        self.assertEqual(row.email, "me@example.com")
        token = signing.dumps({"uid": self.user.pk, "nonce": str(row.nonce)}, salt=TOKEN_SALT)
        url = reverse("verify_account_email", args=[token])
        self.assertEqual(self.client.get(url).status_code, 200)
        row.refresh_from_db()
        self.assertIsNone(row.verified_at)
        self.assertEqual(self.client.post(url).status_code, 302)
        row.refresh_from_db()
        self.user.refresh_from_db()
        self.assertIsNotNone(row.verified_at)
        self.assertEqual(self.user.email, row.email)
        self.assertEqual(self.client.post(url).status_code, 404)

    def test_reset_lookup_excludes_unverified_addresses(self):
        self.user.email = "person@example.com"
        self.user.save(update_fields=["email"])
        row = AccountEmail.objects.create(user=self.user, email=self.user.email)
        self.assertEqual(list(VerifiedPasswordResetForm().get_users(self.user.email)), [])
        row.verified_at = timezone.now()
        row.save(update_fields=["verified_at"])
        self.assertEqual(list(VerifiedPasswordResetForm().get_users(self.user.email)), [self.user])

    @override_settings(PAYMENTS_ENABLED=True, RAZORPAY_KEY_ID="rzp_live_test", RAZORPAY_KEY_SECRET="test", RAZORPAY_WEBHOOK_SECRET="test")
    @patch("apps.billing.services._get_razorpay_client")
    def test_unverified_user_cannot_create_paid_order(self, provider):
        portfolio = Portfolio.objects.create(owner=self.user, slug="recovery-site")
        with self.assertRaisesRegex(PaymentError, "Verify your recovery email"):
            create_razorpay_order(self.user, portfolio, 30)
        provider.assert_not_called()
