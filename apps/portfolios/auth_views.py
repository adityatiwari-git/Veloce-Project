"""Authentication views for signup, login, and POST-only logout."""

from django.contrib.auth import login, logout
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST

from apps.portfolios.rate_limit import get_client_key, is_rate_limited, rate_limit_response


def _capture_ref(request: HttpRequest) -> None:
    """Persist a referral slug query parameter into the user's session."""
    ref = (request.GET.get("ref") or "").strip().lower()
    if ref and len(ref) <= 30:
        request.session["referred_by_slug"] = ref


def _safe_next_url(request: HttpRequest, fallback: str = "/dashboard/") -> str:
    """Return a validated same-host redirect URL or the default fallback."""
    candidate = request.POST.get("next") or request.GET.get("next") or ""
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return fallback


@require_http_methods(["GET", "POST"])
def signup_view(request: HttpRequest) -> HttpResponse:
    """Register a new user account with rate limiting and safe redirects."""
    _capture_ref(request)
    if request.user.is_authenticated:
        return redirect("/dashboard/")
    if request.method == "POST":
        if is_rate_limited("auth", get_client_key(request), limit=12, window_seconds=60):
            return rate_limit_response()
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect(_safe_next_url(request))
    else:
        form = UserCreationForm()
    return render(
        request,
        "registration/signup.html",
        {"form": form, "next": request.GET.get("next", "")},
    )


@require_http_methods(["GET", "POST"])
def login_view(request: HttpRequest) -> HttpResponse:
    """Sign in an existing user with rate limiting and safe next redirect."""
    _capture_ref(request)
    if request.user.is_authenticated:
        return redirect("/dashboard/")
    if request.method == "POST":
        if is_rate_limited("auth", get_client_key(request), limit=15, window_seconds=60):
            return rate_limit_response()
        form = AuthenticationForm(request, data=request.POST)
        if form.is_valid():
            login(request, form.get_user())
            return redirect(_safe_next_url(request))
    else:
        form = AuthenticationForm(request)
    return render(
        request,
        "registration/login.html",
        {"form": form, "next": request.GET.get("next", "")},
    )


@require_POST
def logout_view(request: HttpRequest) -> HttpResponse:
    """Log out the current user via POST only."""
    logout(request)
    return redirect("/")
