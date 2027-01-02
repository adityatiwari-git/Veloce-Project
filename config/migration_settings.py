"""Use Neon's direct database connection for schema migrations and administrative tasks."""

import os

from .settings import *  # noqa: F403
from .settings import _build_database_config

_direct_url = os.getenv("DATABASE_URL_UNPOOLED", "").strip()
if _direct_url:
    DATABASES = {"default": _build_database_config(_direct_url, BASE_DIR, DEBUG)}  # noqa: F405
    if "-pooler." in DATABASES["default"]["HOST"]:
        raise ImproperlyConfigured("DATABASE_URL_UNPOOLED must be a direct, not pooled, connection.")  # noqa: F405
elif "-pooler." in DATABASES["default"].get("HOST", ""):  # noqa: F405
    raise ImproperlyConfigured("Set DATABASE_URL_UNPOOLED before migrating a pooled Neon database.")  # noqa: F405
