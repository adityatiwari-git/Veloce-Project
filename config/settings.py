"""Django settings for the Veloce project."""

import os
import re
import math
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

_INSECURE_SECRET = "dev-insecure-change-me"


def _get_bool(name: str, default: bool = False) -> bool:
    """Read a boolean environment variable, falling back on blank values."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _get_int(name: str, default: int) -> int:
    """Read an integer environment variable, falling back on blank values."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return int(raw.strip())


def _normalize_base_domain(raw: str) -> str:
    """Normalize and validate BASE_DOMAIN as a bare lowercase hostname."""
    domain = raw.strip().lower().strip(".")
    labels = domain.split(".")
    if len(domain) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels):
        raise ImproperlyConfigured("BASE_DOMAIN must be a bare hostname such as lvh.me or veloce.in.")
    return domain


def _build_allowed_hosts(base_domain: str, debug: bool) -> list[str]:
    """Build ALLOWED_HOSTS from env values, BASE_DOMAIN, and dev loopback hosts."""
    raw = os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1" if debug else "")
    hosts = [item.strip() for item in raw.split(",") if item.strip()]
    required = [base_domain, f".{base_domain}"]
    if not debug and any(host not in required for host in hosts):
        raise ImproperlyConfigured("Production DJANGO_ALLOWED_HOSTS must contain only BASE_DOMAIN and its tenant wildcard.")
    if debug:
        required.extend(["127.0.0.1", "localhost"])
    for host in required:
        if host not in hosts:
            hosts.append(host)
    return hosts


def _build_main_site_url(base_domain: str, debug: bool) -> str:
    """Return the main platform base URL using scheme and port for the active mode."""
    return f"http://{base_domain}:8000" if debug else f"https://{base_domain}"


def _build_csrf_origins(base_domain: str, debug: bool) -> list[str]:
    """Build CSRF_TRUSTED_ORIGINS restricted to the main platform host only."""
    raw = os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "")
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    defaults = [f"https://{base_domain}"]
    if not debug and any(origin not in defaults for origin in origins):
        raise ImproperlyConfigured("Production CSRF origins must be the HTTPS main platform host only.")
    if debug:
        defaults.extend([f"http://{base_domain}:8000", "http://localhost:8000", "http://127.0.0.1:8000"])
    for origin in defaults:
        if origin not in origins:
            origins.append(origin)
    return origins


def _build_database_config(database_url: str, base_dir: Path, debug: bool) -> dict[str, Any]:
    """Return a Django DATABASES default dict from DATABASE_URL or local SQLite."""
    if not database_url:
        if not debug:
            raise ImproperlyConfigured("DATABASE_URL is required when DJANGO_DEBUG=False.")
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": base_dir / "db.sqlite3"}
    parsed = urlparse(database_url)
    if parsed.scheme not in {"postgres", "postgresql"}:
        raise ImproperlyConfigured("DATABASE_URL must use the postgres:// or postgresql:// scheme.")
    if not parsed.hostname or not parsed.path.lstrip("/") or not parsed.username:
        raise ImproperlyConfigured("DATABASE_URL must include a host, database and username.")
    options = {key: vals[0] for key, vals in parse_qs(parsed.query).items() if vals}
    if not debug:
        options.setdefault("sslmode", "require")
        if options["sslmode"] not in {"require", "verify-ca", "verify-full"}:
            raise ImproperlyConfigured("Production DATABASE_URL must require TLS (require, verify-ca or verify-full).")
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parsed.path.lstrip("/")),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or "",
        "PORT": str(parsed.port or 5432),
        "CONN_MAX_AGE": _get_int("DB_CONN_MAX_AGE", 60),
        "CONN_HEALTH_CHECKS": True,
        # Neon transaction poolers cannot guarantee session-bound cursors.
        "DISABLE_SERVER_SIDE_CURSORS": "-pooler." in (parsed.hostname or ""),
        "OPTIONS": options,
    }


def _build_cache_config(redis_url: str, debug: bool) -> dict[str, Any]:
    """Require a shared production cache for cross-worker abuse limits."""
    if redis_url:
        if urlparse(redis_url).scheme not in {"redis", "rediss", "unix"}:
            raise ImproperlyConfigured("REDIS_URL must use redis://, rediss:// or unix://.")
        parsed = urlparse(redis_url)
        if not debug and parsed.scheme == "redis" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ImproperlyConfigured("External production Redis requires a TLS rediss:// URL.")
        return {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": redis_url,
                "OPTIONS": {"socket_connect_timeout": 5, "socket_timeout": 5}}
    if not debug:
        raise ImproperlyConfigured("REDIS_URL is required when DJANGO_DEBUG=False for shared rate limits.")
    return {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}


def _resolve_secret_key(debug: bool) -> str:
    """Return DJANGO_SECRET_KEY and refuse placeholder values in production."""
    key = os.getenv("DJANGO_SECRET_KEY", "").strip()
    if not debug and (not key or key == _INSECURE_SECRET or key.startswith("replace-with-a-long-random-secret-key") or len(key) < 32):
        raise ImproperlyConfigured("Set a strong random DJANGO_SECRET_KEY (32+ chars) when DJANGO_DEBUG=False.")
    return key or _INSECURE_SECRET


DEBUG: bool = _get_bool("DJANGO_DEBUG", default=False)
SITE_NAME: str = os.getenv("SITE_NAME", "Veloce").strip() or "Veloce"
SUPPORT_EMAIL: str = os.getenv("SUPPORT_EMAIL", "veloce.page@gmail.com").strip()
if SUPPORT_EMAIL:
    try:
        validate_email(SUPPORT_EMAIL)
    except ValidationError as exc:
        raise ImproperlyConfigured("SUPPORT_EMAIL must be a valid email address.") from exc
ACCOUNT_EMAIL_ENABLED: bool = _get_bool("ACCOUNT_EMAIL_ENABLED", default=False)
EMAIL_DELIVERY = os.getenv("EMAIL_DELIVERY", "smtp").strip().lower()
if EMAIL_DELIVERY not in {"smtp", "brevo"}:
    raise ImproperlyConfigured("EMAIL_DELIVERY must be smtp or brevo.")
_brevo_api_key = os.getenv("BREVO_API_KEY", "").strip()
_smtp_host = os.getenv("SMTP_HOST", "").strip()
_smtp_user = os.getenv("SMTP_USER", "").strip()
_smtp_password = os.getenv("SMTP_PASSWORD", "")
_smtp_tls = _get_bool("SMTP_USE_TLS", default=True)
_smtp_ssl = _get_bool("SMTP_USE_SSL", default=False)
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "").strip()
PASSWORD_RESET_TIMEOUT = 3600
if ACCOUNT_EMAIL_ENABLED and not DEBUG:
    if EMAIL_DELIVERY == "brevo" and not all((_brevo_api_key, DEFAULT_FROM_EMAIL)):
        raise ImproperlyConfigured("Account recovery requires BREVO_API_KEY and DEFAULT_FROM_EMAIL.")
    if EMAIL_DELIVERY == "smtp":
        if not all((_smtp_host, _smtp_user, _smtp_password, DEFAULT_FROM_EMAIL)):
            raise ImproperlyConfigured("Account recovery requires SMTP credentials and DEFAULT_FROM_EMAIL.")
        if _smtp_tls == _smtp_ssl:
            raise ImproperlyConfigured("Production SMTP must use exactly one of TLS or SSL.")
if EMAIL_DELIVERY == "brevo":
    MAILERS = {"default": {"BACKEND": "config.brevo_email.BrevoEmailBackend",
                          "OPTIONS": {"api_key": _brevo_api_key, "timeout": 15}}}
else:
    MAILERS = {
        "default": {
            "BACKEND": "django.core.mail.backends.smtp.EmailBackend" if (_smtp_host or not DEBUG) else "django.core.mail.backends.console.EmailBackend",
            **({"OPTIONS": {"host": _smtp_host or "localhost", "username": _smtp_user, "password": _smtp_password,
                             "port": _get_int("SMTP_PORT", 465 if _smtp_ssl else 587),
                             "use_tls": _smtp_tls, "use_ssl": _smtp_ssl, "timeout": 15}} if (_smtp_host or not DEBUG) else {}),
        }
    }
LAUNCH_PREVIEW = _get_bool("LAUNCH_PREVIEW", default=False)
BASE_DOMAIN: str = _normalize_base_domain(os.getenv("BASE_DOMAIN") or ("lvh.me" if DEBUG else os.getenv("RENDER_EXTERNAL_HOSTNAME", "")))
_raw_display = os.getenv("DISPLAY_DOMAIN", "").strip()
DISPLAY_DOMAIN: str = _normalize_base_domain(_raw_display) if _raw_display else ("veloce.in" if DEBUG else BASE_DOMAIN)
if not DEBUG and DISPLAY_DOMAIN != BASE_DOMAIN:
    raise ImproperlyConfigured("Production DISPLAY_DOMAIN must match BASE_DOMAIN.")
SECRET_KEY: str = _resolve_secret_key(DEBUG)
MAIN_SITE_URL: str = _build_main_site_url(BASE_DOMAIN, DEBUG)
ALLOWED_HOSTS: list[str] = _build_allowed_hosts(BASE_DOMAIN, DEBUG)
CSRF_TRUSTED_ORIGINS: list[str] = _build_csrf_origins(BASE_DOMAIN, DEBUG)
TRUSTED_PROXY_COUNT: int = max(0, _get_int("TRUSTED_PROXY_COUNT", 0 if DEBUG else 1))

# Business rules & pricing (paise)
PLAN_TRIAL_DAYS: int = max(1, _get_int("PLAN_TRIAL_DAYS", 3))
PLAN_30D_INTRO_PAISE: int = max(100, _get_int("PLAN_30D_INTRO_PAISE", 900))
PLAN_30D_PAISE: int = max(100, _get_int("PLAN_30D_PAISE", 4900))
PLAN_60D_PAISE: int = max(100, _get_int("PLAN_60D_PAISE", 8900))
PLAN_90D_PAISE: int = max(100, _get_int("PLAN_90D_PAISE", 11900))
PLAN_120D_PAISE: int = max(100, _get_int("PLAN_120D_PAISE", 14900))
MAX_FREE_GENERATIONS: int = max(0, _get_int("MAX_FREE_GENERATIONS", 2))
AI_FREE_DAILY_ATTEMPTS: int = max(0, _get_int("AI_FREE_DAILY_ATTEMPTS", 2))
AI_PAID_DAILY_ATTEMPTS: int = max(0, _get_int("AI_PAID_DAILY_ATTEMPTS", 10))
AI_IP_DAILY_ATTEMPTS: int = max(0, _get_int("AI_IP_DAILY_ATTEMPTS", 20))
AI_GLOBAL_DAILY_ATTEMPTS: int = max(0, _get_int("AI_GLOBAL_DAILY_ATTEMPTS", 200))

# External service credentials
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite").strip() or "gemini-2.5-flash-lite"
GEMINI_TIMEOUT_SECONDS: float = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "30").strip() or "30")
if not math.isfinite(GEMINI_TIMEOUT_SECONDS) or not 1 <= GEMINI_TIMEOUT_SECONDS <= 60:
    raise ImproperlyConfigured("GEMINI_TIMEOUT_SECONDS must be between 1 and 60.")
RAZORPAY_KEY_ID: str = os.getenv("RAZORPAY_KEY_ID", "").strip()
RAZORPAY_KEY_SECRET: str = os.getenv("RAZORPAY_KEY_SECRET", "").strip()
RAZORPAY_WEBHOOK_SECRET: str = os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()
PAYMENTS_ENABLED: bool = _get_bool("PAYMENTS_ENABLED", default=False)
if PAYMENTS_ENABLED and not all((RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, RAZORPAY_WEBHOOK_SECRET)):
    raise ImproperlyConfigured("PAYMENTS_ENABLED requires Razorpay key ID, key secret and webhook secret.")
if PAYMENTS_ENABLED and not DEBUG and not RAZORPAY_KEY_ID.startswith("rzp_live_"):
    raise ImproperlyConfigured("Production PAYMENTS_ENABLED requires a live Razorpay key ID.")
if PAYMENTS_ENABLED and not DEBUG and not SUPPORT_EMAIL:
    raise ImproperlyConfigured("Set SUPPORT_EMAIL before enabling live paid checkout.")
if PAYMENTS_ENABLED and not DEBUG and not ACCOUNT_EMAIL_ENABLED:
    raise ImproperlyConfigured("Enable verified recovery email before enabling live paid checkout.")
ALLOW_LOCAL_DEV_PAYMENTS: bool = bool(
    DEBUG and _get_bool("ALLOW_LOCAL_DEV_PAYMENTS", default=True)
    and not RAZORPAY_KEY_ID and not RAZORPAY_KEY_SECRET and not RAZORPAY_WEBHOOK_SECRET
)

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
    "default": _build_database_config(os.getenv("DATABASE_URL", "").strip(), BASE_DIR, DEBUG),
}

CACHES = {
    "default": _build_cache_config(os.getenv("REDIS_URL", "").strip(), DEBUG),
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

# Allow bounded multipart overhead for valid 5 MB PDFs (validated by the upload handler).
FILE_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 200
DATA_UPLOAD_MAX_NUMBER_FILES = 1

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedStaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        ),
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Deny framing globally; preview_render_view opts into SAMEORIGIN explicitly
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_DOMAIN = None
CSRF_COOKIE_DOMAIN = None
SESSION_COOKIE_PATH = "/"
CSRF_COOKIE_PATH = "/"
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
SECURE_CONTENT_TYPE_NOSNIFF = True

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {"format": "%(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "simple"},
    },
    "loggers": {
        "apps": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_NAME = "__Host-veloce-session"
    CSRF_COOKIE_NAME = "__Host-veloce-csrftoken"
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = False
    # Preloading browser HSTS is a separate, long-lived domain decision. Keep
    # the intentional warning out of the strict deployment gate until approved.
    SILENCED_SYSTEM_CHECKS = ["security.W021"]
    SECURE_SSL_REDIRECT = _get_bool("DJANGO_SECURE_SSL_REDIRECT", default=True)
    SECURE_REDIRECT_EXEMPT = [r"^health/$"]
