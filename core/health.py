"""GET /health/ for Docker, the deploy script and uptime monitors."""
import logging

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

logger = logging.getLogger(__name__)


def _check_database():
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()


def _check_cache():
    cache.set("health:ping", "pong", timeout=10)
    if cache.get("health:ping") != "pong":
        raise RuntimeError("cache read-back failed")


def _check_redis():
    """Redis itself (Celery broker and the WebSocket channel layer use it
    too), even when the cache backend is not Redis."""
    import redis
    from django.conf import settings

    client = redis.Redis(host=settings.REDIS_HOST, port=6379, socket_timeout=2, socket_connect_timeout=2)
    try:
        if not client.ping():
            raise RuntimeError("no PONG")
    finally:
        client.close()


@never_cache
@require_GET
def health(request):
    """200 {"status": "ok"} when the database, the cache and Redis answer,
    else 503.

    Error details go to the log, not the response.
    """
    checks = {}
    checks_to_run = [("database", _check_database), ("cache", _check_cache)]
    if getattr(settings, "HEALTH_CHECK_REDIS", True):
        checks_to_run.append(("redis", _check_redis))
    for name, check in checks_to_run:
        try:
            check()
            checks[name] = "ok"
        except Exception:  # noqa: BLE001 - any failure means unhealthy
            logger.exception("Health check failed: %s", name)
            checks[name] = "error"
    healthy = all(value == "ok" for value in checks.values())
    return JsonResponse(
        {"status": "ok" if healthy else "error", "checks": checks},
        status=200 if healthy else 503,
    )
