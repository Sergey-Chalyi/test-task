"""Test settings: SQLite + eager Celery + in-memory email.

Lets the suite run anywhere without Postgres/Redis. The application code is
database-agnostic (no Postgres-only fields), and the bulk upserts used rely on
``ON CONFLICT``, which modern SQLite supports.
"""
from .settings import *  # noqa: F401,F403

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

# Run Celery tasks synchronously and surface exceptions in tests.
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
