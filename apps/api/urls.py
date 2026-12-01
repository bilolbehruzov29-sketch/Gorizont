from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("users", views.UserViewSet, basename="user")
router.register("courses", views.CourseViewSet, basename="course")
router.register("enrollments", views.EnrollmentViewSet, basename="enrollment")
router.register("lessons", views.LessonViewSet, basename="lesson")
router.register("assignments", views.AssignmentViewSet, basename="assignment")
router.register("submissions", views.SubmissionViewSet, basename="submission")
router.register("grades", views.GradeViewSet, basename="grade")
router.register("notifications", views.NotificationViewSet, basename="notification")
router.register("live-classes", views.LiveClassViewSet, basename="liveclass")

urlpatterns = [
    path("me/", views.me, name="api-me"),
    path("schedule/events/", views.schedule_events, name="api-schedule"),
    path("", include(router.urls)),
]
