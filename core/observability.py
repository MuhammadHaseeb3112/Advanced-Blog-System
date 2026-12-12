"""Request IDs, structured (JSON) logs and Sentry.

* Every request gets an ID: the incoming X-Request-ID header when it looks
  sane (Caddy can set one), otherwise a new one. It is returned in the
  X-Request-ID response header, added to every log line made while handling
  the request, and tagged on Sentry events, so one ID ties a user's report,
  the logs and the error together.
* RequestLogMiddleware writes one line per request (method, path, status,
  duration, user) at INFO.
* With LOG_FORMAT=json (production) every log line is one JSON object.
"""
import contextvars
import logging
import os
import re
import time
import uuid

request_id_var = contextvars.ContextVar("request_id", default="-")

_VALID_ID = re.compile(r"^[A-Za-z0-9._-]{8,128}$")

access_logger = logging.getLogger("mhblogs.request")


def get_request_id():
    return request_id_var.get()


class RequestIDFilter(logging.Filter):
    """Adds `request_id` to every log record."""

    def filter(self, record):
        if not getattr(record, "request_id", None):
            record.request_id = request_id_var.get()
        return True


class RequestLogMiddleware:
    """Sets the request ID and logs one line per request. Must come first."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.META.get("HTTP_X_REQUEST_ID", "")
        request_id = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        request.request_id = request_id
        _tag_sentry(request_id)
        started = time.perf_counter()
        try:
            response = self.get_response(request)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 1)
        response["X-Request-ID"] = request_id
        if not request.path.startswith(("/static/", "/health/")):
            user = getattr(request, "user", None)
            level = logging.ERROR if response.status_code >= 500 else (
                logging.WARNING if response.status_code >= 400 else logging.INFO)
            access_logger.log(
                level,
                "%s %s %s %sms", request.method, request.path, response.status_code, duration_ms,
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.path,
                    "status": response.status_code,
                    "duration_ms": duration_ms,
                    "user_id": user.pk if user is not None and user.is_authenticated else None,
                },
            )
        request_id_var.reset(token)
        return response


def _tag_sentry(request_id):
    try:
        import sentry_sdk
    except ImportError:
        return
    sentry_sdk.set_tag("request_id", request_id)


def build_logging(json_logs, level="INFO"):
    """LOGGING dict: JSON lines (production) or readable text (development)."""
    formatter = (
        {
            "()": "pythonjsonlogger.json.JsonFormatter",
            "fmt": "%(asctime)s %(levelname)s %(name)s %(message)s %(request_id)s",
            "rename_fields": {"asctime": "time", "levelname": "level", "name": "logger"},
            "timestamp": False,
        }
        if json_logs
        else {"format": "%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s"}
    )
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {"request_id": {"()": "core.observability.RequestIDFilter"}},
        "formatters": {"main": formatter},
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": "main",
                "filters": ["request_id"],
            },
        },
        "root": {"handlers": ["console"], "level": level},
        "loggers": {
            # Our one-line-per-request log replaces Django's and uvicorn's.
            "django.server": {"level": "WARNING"},
            "django.request": {"level": "ERROR"},
            "uvicorn.access": {"handlers": [], "level": "WARNING", "propagate": False},
            "axes": {"level": "WARNING"},
        },
    }


def init_sentry(environment):
    """Backend error tracking (Django, Celery, Redis) when SENTRY_DSN is set."""
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn:
        return False
    import sentry_sdk

    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        release=os.getenv("SENTRY_RELEASE") or None,
        traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.05")),
        send_default_pii=False,
    )
    return True


def monitoring(request):
    """Template context: Sentry loader URL (if any) and this request's ID."""
    from django.conf import settings

    return {
        "sentry_loader_url": getattr(settings, "SENTRY_LOADER_URL", ""),
        "request_id": getattr(request, "request_id", ""),
    }
