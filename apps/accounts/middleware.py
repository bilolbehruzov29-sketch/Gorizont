from django.utils import timezone, translation


class UserLanguageMiddleware:
    """Activate the logged-in user's preferred language unless a language was chosen explicitly."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user and user.is_authenticated and not request.COOKIES.get("django_language"):
            translation.activate(user.preferred_language)
            request.LANGUAGE_CODE = user.preferred_language
        return self.get_response(request)


class ActivityMiddleware:
    """Track last activity at most once per 5 minutes per user."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user and user.is_authenticated:
            now = timezone.now()
            if not user.last_activity or (now - user.last_activity).total_seconds() > 300:
                user.touch()
        return self.get_response(request)
