from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path

from apps.core.views import protected_media

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("i18n/", include("django.conf.urls.i18n")),
    path("accounts/", include("apps.accounts.urls")),
    path("courses/", include("apps.courses.urls")),
    path("live/", include("apps.live.urls")),
    path("assessments/", include("apps.assessments.urls")),
    path("schedule/", include("apps.schedule.urls")),
    path("", include("apps.notifications.urls")),
    path("", include("apps.gamification.urls")),
    path("ai/", include("apps.ai_tutor.urls")),
    path("library/", include("apps.library.urls")),
    path("reader/", include("apps.reader.urls")),
    path("", include("apps.school.urls")),
    path("api/v1/", include("apps.api.urls")),
    re_path(r"^media/(?P<path>.+)$", protected_media, name="media"),
    path("", include("apps.core.urls")),
]

handler403 = "apps.core.errors.forbidden"
handler404 = "apps.core.errors.not_found"
handler500 = "apps.core.errors.server_error"

admin.site.site_header = "Горизонт — администрирование"
admin.site.site_title = "Горизонт"
