"""Helpers for django-axes (login rate limiting)."""
from django.conf import settings


def axes_username(request, credentials=None):
    """The login name from a form post, the JWT token API or authenticate().

    The site login form calls the field "username" but holds the email, the
    JWT endpoint sends "email", and the admin login sends "username".
    """
    for source in (credentials or {}, getattr(request, "data", None) or {}, request.POST):
        try:
            value = source.get("username") or source.get("email")
        except AttributeError:
            continue
        if value:
            return str(value).strip().lower()
    return None


def client_ip(request):
    """The visitor's IP address.

    Behind the reverse proxy (TRUST_X_FORWARDED_FOR=True in production) every
    request comes from the proxy, so the address is the last entry of
    X-Forwarded-For, which the proxy itself appends and visitors cannot fake.
    """
    if getattr(settings, "TRUST_X_FORWARDED_FOR", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if parts:
            return parts[-1]
    return request.META.get("REMOTE_ADDR")


# =========================================
# LOGIN RATE LIMIT PER IP (on top of django-axes)
# =========================================
# django-axes locks one account from one IP after 5 failures. This adds a
# limit per IP across all accounts: LOGIN_IP_RATE_LIMIT = (failures,
# seconds), 10 per minute by default. Over the limit, login POSTs from that
# IP get 429 until the minute is over.

LOGIN_PATHS = ("/accounts/login/", "/admin/login/", "/api/token/")


def _ip_key(ip):
    return f"login-failures:ip:{ip}"


def _ip_limit():
    return getattr(settings, "LOGIN_IP_RATE_LIMIT", (10, 60))


def record_failed_login(sender, credentials=None, request=None, **kwargs):
    from django.core.cache import cache

    if request is None:
        return
    ip = client_ip(getattr(request, "_request", request))
    if not ip:
        return
    _limit, window = _ip_limit()
    key = _ip_key(ip)
    cache.add(key, 0, timeout=window)
    try:
        cache.incr(key)
    except ValueError:  # expired between add() and incr()
        cache.set(key, 1, timeout=window)


def ip_is_limited(request):
    from django.core.cache import cache

    ip = client_ip(request)
    limit, _window = _ip_limit()
    return bool(ip) and (cache.get(_ip_key(ip)) or 0) >= limit


class LoginIPRateLimitMiddleware:
    """Refuse login attempts from an IP with too many recent failures."""

    message = "Too many failed login attempts from your network. Try again in a minute."

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == "POST" and request.path.startswith(LOGIN_PATHS) and ip_is_limited(request):
            return self.reject(request)
        return self.get_response(request)

    def reject(self, request):
        from django.http import JsonResponse
        from django.shortcuts import render

        if request.path.startswith("/api/"):
            response = JsonResponse({"detail": self.message}, status=429)
        else:
            response = render(request, "accounts/locked_out.html", {"ip_limited": True}, status=429)
        response["Retry-After"] = str(_ip_limit()[1])
        return response
