"""Verified private recovery addresses and rate-limited Django password resets."""

import hashlib
import hmac
import logging
import uuid

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.views import PasswordResetView
from django.core import signing
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from apps.portfolios.models import AccountEmail
from apps.portfolios.rate_limit import get_client_key, get_ip_key, is_rate_limited, rate_limit_response

logger = logging.getLogger(__name__)
TOKEN_SALT = "veloce.account-email.v1"


def email_verified(user):
    """Return whether a private and verified recovery address belongs to this user."""
    return bool(user.is_authenticated and AccountEmail.objects.filter(user=user, verified_at__isnull=False).exists())


class RecoveryEmailForm(forms.Form):
    email = forms.EmailField(max_length=254)
    password = forms.CharField(widget=forms.PasswordInput, max_length=1024)


def _recipient_key(email):
    """Use a keyed digest instead of a raw email address in the rate-limit cache."""
    return hmac.new(settings.SECRET_KEY.encode(), email.encode(), hashlib.sha256).hexdigest()


def _mail_limited(request, email, bucket):
    """Bound mail sending by client, network, recipient and deployment."""
    return (
        is_rate_limited(bucket + "_account", get_client_key(request), 3, 3600)
        or is_rate_limited(bucket + "_network", get_ip_key(request), 10, 3600)
        or is_rate_limited(bucket + "_recipient", _recipient_key(email), 3, 3600)
        or is_rate_limited(bucket + "_global", "all", 100, 3600)
    )


def _prepare_verification(user, email):
    """Rotate the nonce so older email verification links cannot be reused."""
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        row, _ = AccountEmail.objects.get_or_create(user=user, defaults={"email": email})
        if row.verified_at:
            return None
        row.email, row.nonce = email, uuid.uuid4()
        row.save(update_fields=["email", "nonce"])
    return signing.dumps({"uid": user.pk, "nonce": str(row.nonce)}, salt=TOKEN_SALT)


@never_cache
@login_required
@sensitive_post_parameters("password")
@require_http_methods(["GET", "POST"])
def account_email_view(request):
    """Allow signed-in users to register a private recovery email using their password."""
    if not settings.ACCOUNT_EMAIL_ENABLED:
        raise Http404
    row = AccountEmail.objects.filter(user=request.user).first()
    if row and row.verified_at:
        return render(request, "registration/account_email.html", {"identity": row})
    form = RecoveryEmailForm(request.POST or None, initial={"email": row.email if row else ""})
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].strip().lower()
        if _mail_limited(request, email, "verify_email"):
            return rate_limit_response(retry_after=3600)
        if not request.user.check_password(form.cleaned_data["password"]):
            form.add_error("password", "Current password is incorrect.")
        else:
            token = _prepare_verification(request.user, email)
            if token:
                url = settings.MAIN_SITE_URL + reverse("verify_account_email", args=[token])
                try:
                    sent = send_mail("Verify your Veloce recovery email", f"Confirm your recovery email within 24 hours: {url}\n\nIf you did not request this, ignore this message.", settings.DEFAULT_FROM_EMAIL, [email])
                    if sent != 1:
                        raise RuntimeError("No verification email was sent")
                    messages.success(request, "Check your email for a verification link. It expires in 24 hours.")
                except Exception as exc:
                    logger.warning("Recovery verification delivery failed (%s)", type(exc).__name__)
                    messages.error(request, "Email delivery is temporarily unavailable. Please try again later.")
            return redirect("account_email")
    return render(request, "registration/account_email.html", {"form": form, "identity": row})


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def verify_account_email_view(request, token):
    """Verify a single-use, account-bound signed link through a CSRF-protected POST."""
    if not settings.ACCOUNT_EMAIL_ENABLED:
        raise Http404
    try:
        data = signing.loads(token, salt=TOKEN_SALT, max_age=86400)
        if data.get("uid") != request.user.pk:
            raise signing.BadSignature
        nonce = uuid.UUID(data["nonce"])
    except (signing.BadSignature, ValueError, TypeError, KeyError, AttributeError):
        raise Http404("Invalid or expired verification link.")
    if not AccountEmail.objects.filter(user=request.user, nonce=nonce, verified_at__isnull=True).exists():
        raise Http404("Invalid or expired verification link.")
    if request.method == "GET":
        response = render(request, "registration/verify_email.html")
        response["Referrer-Policy"] = "no-referrer"
        return response
    try:
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
            row = AccountEmail.objects.select_for_update().filter(user=user, nonce=nonce, verified_at__isnull=True).first()
            if row is None:
                raise Http404("Invalid or expired verification link.")
            row.verified_at, row.nonce = timezone.now(), uuid.uuid4()
            row.save(update_fields=["verified_at", "nonce"])
            user.email = row.email
            user.save(update_fields=["email"])
    except IntegrityError:
        messages.error(request, "This address could not be verified. Enter a different recovery address.")
        return redirect("account_email")
    messages.success(request, "Recovery email verified. You can now recover your account by email.")
    return redirect("account_email")


class VerifiedPasswordResetForm(PasswordResetForm):
    def get_users(self, email):
        """Only send reset links to a unique, verified account recovery address."""
        users = get_user_model().objects.filter(is_active=True, email__iexact=email, account_email__email__iexact=email, account_email__verified_at__isnull=False)
        return (user for user in users if user.has_usable_password())


class RateLimitedPasswordResetView(PasswordResetView):
    form_class = VerifiedPasswordResetForm

    @method_decorator(never_cache)
    def dispatch(self, request, *args, **kwargs):
        """Keep password-reset mail abuse bounded and do not enumerate registered emails."""
        if not settings.ACCOUNT_EMAIL_ENABLED:
            raise Http404
        if request.method == "POST":
            email = (request.POST.get("email") or "").strip().lower()[:254]
            if _mail_limited(request, email, "reset_password"):
                return rate_limit_response(retry_after=3600)
        return super().dispatch(request, *args, **kwargs)
