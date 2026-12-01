from django.conf import settings

from .models import PlatformSettings


def integration_status():
    from apps.school.integrations.base import official_available

    return {
        "ai": bool(settings.OPENAI_API_KEY),
        "youtube": bool(settings.YOUTUBE_API_KEY),
        "edonish": official_available(),
        "youtube_oauth": bool(settings.YOUTUBE_OAUTH_REFRESH_TOKEN and settings.YOUTUBE_OAUTH_CLIENT_ID),
        "stt": bool(settings.STT_ENABLED and settings.OPENAI_API_KEY),
        "email": settings.EMAIL_BACKEND != "django.core.mail.backends.console.EmailBackend",
        "redis": bool(settings.REDIS_URL),
    }


SCHOOL_PREFIXES = ("/school/", "/settings/integrations/", "/reader/textbook/")


def current_env(request):
    path = request.path
    if path.startswith(SCHOOL_PREFIXES):
        return "school"
    if path.startswith("/hub/"):
        return "hub"
    return "learning"


def platform(request):
    env = current_env(request)
    ctx = {"platform": PlatformSettings.load(), "integrations": integration_status(), "env": env,
           "media_persistent": settings.MEDIA_PERSISTENT, "test_mode_notice": settings.TEST_MODE_NOTICE}
    user = getattr(request, "user", None)
    if user and user.is_authenticated and env in ("school", "learning") and hasattr(request, "session"):
        request.session["ev_env"] = env
    if user and user.is_authenticated:
        if env == "school":
            from apps.school.admin_config import ADMIN_NAV
            from apps.school.services import open_homework_count

            ctx["school_admin_nav"] = ADMIN_NAV if user.is_platform_admin else []
            if user.is_student:
                ctx["school_homework_open"] = open_homework_count(user)
        ctx["unread_notifications"] = user.notifications.filter(is_read=False).count()
        ctx["unread_messages"] = user.received_messages.filter(is_read=False).count()
        if user.is_platform_admin:
            from apps.courses.models import CourseEnrollment

            ctx["pending_enrollments"] = CourseEnrollment.objects.filter(status="pending").count()
        elif user.is_teacher:
            from apps.assessments.models import AssignmentSubmission
            from apps.courses.models import CourseEnrollment

            ctx["pending_enrollments"] = CourseEnrollment.objects.filter(status="pending", course__teacher=user).count()
            ctx["pending_reviews"] = AssignmentSubmission.objects.filter(
                status="submitted", assignment__course__teacher=user
            ).count()
    return ctx
