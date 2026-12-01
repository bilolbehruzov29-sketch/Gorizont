"""Health check for load balancers (Render, Docker): GET /healthz/ → 200 {"status": "ok"} or 503.

Runs as the first middleware so it answers before host validation and the HTTPS redirect:
the platform probes the app over plain HTTP, sometimes with an internal Host header.
Only a trivial database query is executed; nothing sensitive is returned.
"""
import logging

from django.db import connection
from django.http import JsonResponse

logger = logging.getLogger(__name__)
PATH = "/healthz/"


class HealthCheckMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == PATH and request.method in ("GET", "HEAD"):
            try:
                with connection.cursor() as cur:
                    cur.execute("SELECT 1")
                    cur.fetchone()
            except Exception as exc:  # noqa: BLE001 - any DB failure means "unhealthy"
                logger.warning("health check: database unavailable (%s)", exc.__class__.__name__)
                return JsonResponse({"status": "error", "database": "unavailable"}, status=503)
            return JsonResponse({"status": "ok"})
        return self.get_response(request)


class ProxyHttpsRedirectMiddleware:
    """Redirect to HTTPS only when the proxy explicitly reports plain HTTP (X-Forwarded-Proto: http).

    Safer than SECURE_SSL_REDIRECT behind platforms that may omit the header: a missing header never causes a
    redirect loop. Enabled with PROXY_HTTPS_REDIRECT=True.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.conf import settings
        from django.http import HttpResponsePermanentRedirect

        if getattr(settings, "PROXY_HTTPS_REDIRECT", False) and request.META.get("HTTP_X_FORWARDED_PROTO", "").lower() == "http":
            return HttpResponsePermanentRedirect(f"https://{request.get_host()}{request.get_full_path()}")
        return self.get_response(request)
