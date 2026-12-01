import socket
import sys
from urllib.parse import urlparse

from .base import *  # noqa: F401,F403
from .base import REDIS_URL


def _redis_up(url):
    try:
        u = urlparse(url)
        with socket.create_connection((u.hostname or "localhost", u.port or 6379), timeout=0.5):
            return True
    except OSError:
        return False


# Development convenience: without a running Redis fall back to in-process cache, channel layer and eager tasks.
if REDIS_URL and not _redis_up(REDIS_URL):
    print("[dev] Redis is not reachable — using local memory cache, in-memory channels and eager Celery tasks.", file=sys.stderr)
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    CELERY_BROKER_URL = "memory://"
    CELERY_RESULT_BACKEND = None
    CELERY_TASK_ALWAYS_EAGER = True
