"""Gunicorn settings for production (Dockerfile CMD).

Gunicorn manages Uvicorn worker processes, which run the ASGI app: normal
HTTP and the WebSockets (Django Channels) on the same port 8000.

Workers default to 2 x CPU + 1, capped by WEB_MAX_WORKERS (default 4)
because each worker holds its own memory (about 100-150 MB) and its own
database pool (DB_POOL_MAX_SIZE connections). Override with WEB_CONCURRENCY.
"""
import multiprocessing
import os

bind = "0.0.0.0:8000"
worker_class = "uvicorn_worker.UvicornWorker"

_cpu_formula = multiprocessing.cpu_count() * 2 + 1
workers = int(os.getenv("WEB_CONCURRENCY") or min(_cpu_formula, int(os.getenv("WEB_MAX_WORKERS", "4"))))

# Keep-alive between Caddy and the app: Caddy reuses connections, so this
# only needs to cover the gap between its requests.
keepalive = int(os.getenv("WEB_KEEPALIVE", "5"))

# A request that takes longer than this gets its worker restarted.
# WebSockets are not affected (Uvicorn handles them in the event loop).
timeout = int(os.getenv("WEB_TIMEOUT", "30"))
graceful_timeout = int(os.getenv("WEB_GRACEFUL_TIMEOUT", "30"))

# Recycle workers now and then to keep memory in check.
max_requests = int(os.getenv("WEB_MAX_REQUESTS", "2000"))
max_requests_jitter = 200

# Logs: errors from Gunicorn; one line per request comes from Django
# (core/observability.py), so Gunicorn's access log stays off.
accesslog = None
errorlog = "-"
loglevel = os.getenv("WEB_LOG_LEVEL", "info")

# Trust X-Forwarded-* from Caddy on the private Docker network.
forwarded_allow_ips = "*"
