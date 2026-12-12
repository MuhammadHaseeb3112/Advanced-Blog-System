"""Production settings, configured from environment variables.

Runs behind a reverse proxy (Caddy) that terminates HTTPS and forwards
X-Forwarded-Proto, so Django does not redirect to HTTPS itself.
"""
import os

from .base import *  # noqa: F401,F403
from core.observability import build_logging, init_sentry


def env_bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


DEBUG = False

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

# HTTPS is handled by the proxy in front of the app.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = env_bool("SECURE_COOKIES", True)
CSRF_COOKIE_SECURE = env_bool("SECURE_COOKIES", True)
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_REFERRER_POLICY = "same-origin"

# Rate limiting (django-axes) uses the visitor IP from X-Forwarded-For.
TRUST_X_FORWARDED_FOR = True

SITE_URL = f"https://{ALLOWED_HOSTS[0]}" if ALLOWED_HOSTS else SITE_URL  # noqa: F405

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# Public demo: shared demo accounts, no outgoing email (see core/demo.py).
if DEMO_MODE:  # noqa: F405
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# HTTPS redirects are done by the proxy. HSTS (with includeSubDomains) is
# sent by Django on HTTPS requests; preload is not requested.
SILENCED_SYSTEM_CHECKS = ["security.W008", "security.W021"]


# =========================
# MONITORING
# =========================
# JSON log lines (one object per line) for `docker compose logs` and any
# log collector; LOG_FORMAT=text switches back to plain text.
LOGGING = build_logging(
    json_logs=os.getenv("LOG_FORMAT", "json").lower() == "json",
    level=os.getenv("LOG_LEVEL", "INFO"),
)

# Sentry: backend errors when SENTRY_DSN is set.
init_sentry(environment=os.getenv("SENTRY_ENVIRONMENT", "production"))

# Browser errors when SENTRY_LOADER_URL is set: the "Loader Script" URL from
# Sentry (Project settings > Client Keys > Loader Script), e.g.
# https://js.sentry-cdn.com/<public key>.min.js. The CSP then also allows
# Sentry's CDN and ingest hosts, and nothing else changes.
SENTRY_LOADER_URL = os.getenv("SENTRY_LOADER_URL", "").strip()
if SENTRY_LOADER_URL:
    SECURE_CSP = {  # noqa: F405
        **SECURE_CSP,  # noqa: F405
        "script-src": [*SECURE_CSP["script-src"], "https://js.sentry-cdn.com", "https://browser.sentry-cdn.com"],  # noqa: F405
        "connect-src": [*SECURE_CSP["connect-src"], "https://*.ingest.sentry.io", "https://*.ingest.us.sentry.io", "https://*.ingest.de.sentry.io"],  # noqa: F405
    }
