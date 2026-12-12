"""Versioned cache keys for public content.

Every cached list, page fragment and API response about posts carries the
current "content version" in its key. Creating, editing, publishing or
deleting a post, and changing categories or tags, bumps the version (see
blog/signals.py), so all of those caches go stale at once and old entries
simply expire. Likes, bookmarks and comments do not bump it (they happen too
often); lists that show their counts use short TTLs instead.

The version is a timestamp, not a counter: if Redis evicts it, the new value
can never match an old key, so nothing stale is served.
"""
import hashlib
import time

from django.core.cache import cache

VERSION_KEY = "content:version"


def content_version():
    version = cache.get(VERSION_KEY)
    if version is None:
        version = time.time_ns()
        cache.add(VERSION_KEY, version, timeout=None)
        version = cache.get(VERSION_KEY, version)
    return version


def bump_content_version(**_kwargs):
    cache.set(VERSION_KEY, time.time_ns(), timeout=None)


def content_cache_key(prefix, *parts):
    """A cache key for `prefix` + parts that changes whenever content does."""
    raw = "|".join(str(part) for part in parts)
    digest = hashlib.sha1(raw.encode()).hexdigest()[:16] if raw else "-"
    return f"{prefix}:{content_version()}:{digest}"
