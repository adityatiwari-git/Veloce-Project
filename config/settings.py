"""Django settings for the Veloce project."""

from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse
import os

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _get_bool(name: str, default: bool = False) -> bool:
    """Read a boolean environment variable."""
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _get_int(name: str, default: int) -> int:
    """Read an integer environment variable."""
    raw = os.getenv(name)
    if not raw:
        return default
    return int(raw.strip())


def _build_allowed_hosts(base_domain: str) -> list[str]:
    """Build ALLOWED_HOSTS from env values, BASE_DOMAIN, and local hosts."""
    raw = os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
    hosts = [item.strip() for item in raw.split(",") if item.strip()]
    for required_host in (base_domain, f".{base_domain}", "127.0.0.1", "localhost"):
        if required_host not in hosts:
            hosts.append(required_host)
    return hosts


def _build_main_site_url(base_domain: str, debug: bool) -> str:
    """Return the main platform base URL using scheme and port for the active mode."""
    if debug:
        return f"http://{base_domain}:8000"
    return f"https://{base_domain}"


def _build_csrf_origins(base_domain: str, debug: bool) -> list[str]:
    """Build CSRF_TRUSTED_ORIGINS for the root domain and wildcard subdomains."""
    origins = [f"https://{base_domain}", f"https://*.{base_domain}"]
    if debug:
        origins.extend(
            [
                f"http://{base_domain}:8000",
                f"http://*.{base_domain}:8000",
                "http://localhost:8000",
                "http://127.0.0.1:8000",
            ]
        )
    return origins


def _build_database_config(database_url: str, base_dir: Path) -> dict[str, Any]:
    """Return a Django DATABASES default dict from DATABASE_URL or SQLite."""
    if not database_url:
        return {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": base_dir / "db.sqlite3",
        }
    parsed = urlparse(database_url)
    query = parse_qs(parsed.query)
    options: dict[str, str] = {}
    if "sslmode" in query:
        options["sslmode"] = query["sslmode"][0]
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": parsed.path.lstrip("/"),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or "",
        "PORT": str(parsed.port or 5432),
        "OPTIONS": options,
    }


SITE_NAME: str = os.getenv("SITE_NAME", "Veloce")
BASE_DOMAIN: str = os.getenv("BASE_DOMAIN", "lvh.me").strip().lower()

SECRET_KEY: str = os.getenv("DJANGO_SECRET_KEY", "dev-insecure-change-me")
DEBUG: bool = _get_bool("DJANGO_DEBUG", default=False)
MAIN_SITE_URL: str = _build_main_site_url(BASE_DOMAIN, DEBUG)
ALLOWED_HOSTS: list[str] = _build_allowed_hosts(BASE_DOMAIN)
CSRF_TRUSTED_ORIGINS: list[str] = _build_csrf_origins(BASE_DOMAIN, DEBUG)

# Business rules & pricing
PLAN_30D_PAISE: int = _get_int("PLAN_30D_PAISE", 900)
PLAN_90D_PAISE: int = _get_int("PLAN_90D_PAISE", 1900)
MAX_FREE_GENERATIONS: int = _get_int("MAX_FREE_GENERATIONS", 2)

# External service credentials
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")
RAZORPAY_KEY_ID: str = os.getenv("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET: str = os.getenv("RAZORPAY_KEY_SECRET", "")
RAZORPAY_WEBHOOK_SECRET: str = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.portfolios",
    "apps.billing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "apps.portfolios.middleware.SecurityHeadersMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "apps.portfolios.middleware.SubdomainRoutingMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.portfolios.context_processors.site_globals",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": _build_database_config(os.getenv("DATABASE_URL", "").strip(), BASE_DIR),
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

LOGIN_URL = "/auth/login/"
LOGIN_REDIRECT_URL = "/dashboard/"
LOGOUT_REDIRECT_URL = "/"

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedStaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        ),
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Production hardening applied automatically when DEBUG=False
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_HTTPONLY = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = False
    SECURE_SSL_REDIRECT = _get_bool("DJANGO_SECURE_SSL_REDIRECT", default=True)

# Allow same-origin iframe embedding for /preview/<id>/
X_FRAME_OPTIONS = "SAMEORIGIN"

