"""Authentication views for signup, login, and POST-only logout."""

from urllib.parse import urlsplit

from django.contrib.auth import login, logout
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from apps.portfolios.models import RESERVED_SLUGS, SLUG_PATTERN
from apps.portfolios.rate_limit import get_client_key, is_rate_limited, rate_limit_response

_DISALLOWED_NEXT_PREFIXES = ("/auth/logout", "/auth/login", "/auth/signup")


def capture_ref(request: HttpRequest) -> str:
    """Validate and persist a referral slug query parameter into the session."""
    ref = (request.GET.get("ref") or "").strip().lower()
    if ref and len(ref) <= 30 and ref not in RESERVED_SLUGS and SLUG_PATTERN.match(ref):
        request.session["referred_by_slug"] = ref
        return ref
    return ""


def _safe_next_url(request: HttpRequest, fallback: str = "/dashboard/") -> str:
    """Return a validated local path starting with a single slash or fallback."""
    candidate = (request.POST.get("next") or request.GET.get("next") or "").strip()
    if not candidate or not candidate.startswith("/") or candidate.startswith("//") or "\\" in candidate or any(ord(char) < 32 or ord(char) == 127 for char in candidate):
        return fallback
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return fallback
    if parsed.scheme or parsed.netloc or any(parsed.path.startswith(p) for p in _DISALLOWED_NEXT_PREFIXES):
        return fallback
    if url_has_allowed_host_and_scheme(candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return candidate
    return fallback


@never_cache
@sensitive_post_parameters("password1", "password2")
@require_http_methods(["GET", "POST"])
def signup_view(request: HttpRequest) -> HttpResponse:
    """Register a new user account with rate limiting and safe redirects."""
    capture_ref(request)
    if request.user.is_authenticated:
        return HttpResponseRedirect("/dashboard/")
    next_url = _safe_next_url(request, fallback="")
    if request.method == "POST":
        if is_rate_limited("signup", get_client_key(request), limit=10, window_seconds=60):
            return rate_limit_response()
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return HttpResponseRedirect(next_url or "/dashboard/")
    else:
        form = UserCreationForm()
    return render(request, "registration/signup.html", {"form": form, "next": next_url})


@never_cache
@sensitive_post_parameters("password")
@require_http_methods(["GET", "POST"])
def login_view(request: HttpRequest) -> HttpResponse:
    """Sign in an existing user with per-client and per-username throttling."""
    capture_ref(request)
    if request.user.is_authenticated:
        return HttpResponseRedirect("/dashboard/")
    next_url = _safe_next_url(request, fallback="")
    if request.method == "POST":
        client_key = get_client_key(request)
        username = (request.POST.get("username") or "").strip().lower()[:64]
        if is_rate_limited("login_ip", client_key, limit=15, window_seconds=60) or (
            username and is_rate_limited("login_user", username, limit=10, window_seconds=300)
        ):
            return rate_limit_response()
        form = AuthenticationForm(request, data=request.POST)
        if form.is_valid():
            login(request, form.get_user())
            return HttpResponseRedirect(next_url or "/dashboard/")
    else:
        form = AuthenticationForm(request)
    return render(request, "registration/login.html", {"form": form, "next": next_url})


@never_cache
@require_POST
def logout_view(request: HttpRequest) -> HttpResponse:
    """Log out the current user via POST only."""
    logout(request)
    return redirect("/")
