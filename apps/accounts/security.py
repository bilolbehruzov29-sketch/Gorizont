"""Login brute-force protection (per IP + username) backed by the Django cache."""
import hashlib

from django.conf import settings
from django.core.cache import cache


def _key(request, username):
    ip = (request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")) if request else ""
    digest = hashlib.sha256(f"{ip}|{(username or '').lower()}".encode()).hexdigest()[:32]
    return f"login-fail:{digest}"


def is_locked(request, username):
    return cache.get(_key(request, username), 0) >= settings.LOGIN_MAX_FAILURES


def register_failure(request, username):
    key = _key(request, username)
    try:
        cache.add(key, 0, settings.LOGIN_LOCKOUT_SECONDS)
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, settings.LOGIN_LOCKOUT_SECONDS)
        return 1


def reset(request, username):
    cache.delete(_key(request, username))
