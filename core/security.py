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
