from django.core.exceptions import PermissionDenied as DjPermissionDenied
from django.core.exceptions import ValidationError as DjValidationError
from django.db.models import Q
from django.utils import timezone
from rest_framework import mixins, permissions, status, viewsets
from rest_framework.decorators import action, api_view
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.accounts.audit import log_action
from apps.accounts.models import User
from apps.assessments.forms import managed_courses
from apps.assessments.models import Assignment, AssignmentSubmission, Grade
from apps.assessments import services as assessment_services
from apps.core.permissions import IsPlatformAdmin, has_role
from apps.courses import services as course_services
from apps.courses.models import Course, CourseEnrollment, Lesson, visible_courses_for
from apps.live.models import LiveClass
from apps.notifications.models import Notification
from apps.schedule.services import build_events

from . import serializers as s


def _drf(exc):
    if isinstance(exc, DjPermissionDenied):
        return PermissionDenied(str(exc) or None)
    return ValidationError(getattr(exc, "messages", [str(exc)]))


@api_view(["GET"])
def me(request):
    return Response(s.UserSerializer(request.user).data)


@api_view(["GET"])
def schedule_events(request):
    start = timezone.now() - timezone.timedelta(days=7)
    end = timezone.now() + timezone.timedelta(days=30)
    return Response(build_events(request.user, start, end, request.query_params.get("course")))


class UserViewSet(viewsets.ModelViewSet):
    serializer_class = s.UserSerializer
    permission_classes = [IsPlatformAdmin]
    queryset = User.objects.all().order_by("id")

    def perform_create(self, serializer):
        user = serializer.save()
        user.set_unusable_password()
        user.save()
        log_action(self.request.user, "user.create", f"API created {user}", user, self.request)

    def perform_update(self, serializer):
        user = serializer.save()
        log_action(self.request.user, "user.update", f"API updated {user}", user, self.request)

    def perform_destroy(self, instance):
        if instance == self.request.user:
            raise ValidationError("Cannot delete yourself")
        log_action(self.request.user, "user.delete", f"API deleted {instance}", instance, self.request)
        instance.delete()


class CourseViewSet(viewsets.ModelViewSet):
    serializer_class = s.CourseSerializer
    lookup_field = "slug"

    def get_queryset(self):
        qs = visible_courses_for(self.request.user)
        if self.request.query_params.get("category"):
            qs = qs.filter(category__slug=self.request.query_params["category"])
        if self.request.query_params.get("q"):
            qs = qs.filter(title__icontains=self.request.query_params["q"])
        return qs

    def perform_create(self, serializer):
        if not has_role(self.request.user, "teacher", "admin"):
            raise PermissionDenied
        teacher = self.request.user if self.request.user.is_teacher else User.objects.filter(pk=self.request.data.get("teacher_id"), role="teacher").first()
        if teacher is None:
            raise ValidationError({"teacher_id": "required for admins"})
        serializer.save(teacher=teacher, created_by=self.request.user)

    def perform_update(self, serializer):
        if not serializer.instance.can_manage(self.request.user):
            raise PermissionDenied
        serializer.save()

    def perform_destroy(self, instance):
        if not self.request.user.is_platform_admin:
            raise PermissionDenied
        instance.delete()

    @action(detail=True, methods=["post"])
    def enroll(self, request, slug=None):
        try:
            e = course_services.request_enrollment(self.get_object(), request.user)
        except (DjPermissionDenied, DjValidationError) as exc:
            raise _drf(exc)
        return Response(s.EnrollmentSerializer(e).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def cancel(self, request, slug=None):
        e = CourseEnrollment.objects.filter(course=self.get_object(), student=request.user).first()
        if not e:
            raise ValidationError("not enrolled")
        try:
            course_services.cancel_enrollment(e, request.user)
        except (DjPermissionDenied, DjValidationError) as exc:
            raise _drf(exc)
        return Response(s.EnrollmentSerializer(e).data)

    @action(detail=True, methods=["get"])
    def lessons(self, request, slug=None):
        course = self.get_object()
        if not course.can_view_content(request.user):
            raise PermissionDenied
        qs = course.lessons.all() if course.can_manage(request.user) else course.lessons.filter(is_published=True)
        return Response(s.LessonSerializer(qs, many=True).data)


class EnrollmentViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = s.EnrollmentSerializer

    def get_queryset(self):
        u = self.request.user
        qs = CourseEnrollment.objects.select_related("student", "course")
        if u.is_platform_admin:
            pass
        elif u.is_teacher:
            qs = qs.filter(course__in=managed_courses(u))
        else:
            qs = qs.filter(student=u)
        if self.request.query_params.get("status"):
            qs = qs.filter(status=self.request.query_params["status"])
        return qs

    def _decide(self, approve):
        try:
            e = course_services.decide_enrollment(self.get_object(), self.request.user, approve, self.request)
        except (DjPermissionDenied, DjValidationError) as exc:
            raise _drf(exc)
        return Response(s.EnrollmentSerializer(e).data)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self._decide(True)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self._decide(False)


class AssignmentViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = s.AssignmentSerializer

    def get_queryset(self):
        u = self.request.user
        if has_role(u, "teacher", "admin"):
            return Assignment.objects.filter(course__in=managed_courses(u))
        ids = u.enrollments.filter(status__in=CourseEnrollment.ACTIVE_STATUSES).values_list("course_id", flat=True)
        return Assignment.objects.filter(course_id__in=ids, is_published=True)

    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        try:
            sub = assessment_services.submit_assignment(self.get_object(), request.user, request.data.get("text", ""), request.FILES.get("file"))
        except (DjPermissionDenied, DjValidationError) as exc:
            raise _drf(exc)
        return Response(s.SubmissionSerializer(sub).data, status=status.HTTP_201_CREATED)


class SubmissionViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = s.SubmissionSerializer

    def get_queryset(self):
        u = self.request.user
        qs = AssignmentSubmission.objects.select_related("student", "assignment")
        if has_role(u, "teacher", "admin"):
            return qs.filter(assignment__course__in=managed_courses(u))
        return qs.filter(student=u)

    @action(detail=True, methods=["post"])
    def grade(self, request, pk=None):
        try:
            sub = assessment_services.grade_submission(self.get_object(), request.user, int(request.data.get("score")), request.data.get("feedback", ""))
        except (TypeError, ValueError):
            raise ValidationError({"score": "integer required"})
        except (DjPermissionDenied, DjValidationError) as exc:
            raise _drf(exc)
        return Response(s.SubmissionSerializer(sub).data)


class GradeViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = s.GradeSerializer

    def get_queryset(self):
        u = self.request.user
        qs = Grade.objects.select_related("course")
        if has_role(u, "teacher", "admin"):
            return qs.filter(course__in=managed_courses(u))
        return qs.filter(student=u)


class NotificationViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = s.NotificationSerializer

    def get_queryset(self):
        return Notification.objects.filter(recipient=self.request.user)

    @action(detail=True, methods=["post"])
    def read(self, request, pk=None):
        n = self.get_object()
        n.is_read = True
        n.save(update_fields=["is_read"])
        return Response(s.NotificationSerializer(n).data)

    @action(detail=False, methods=["post"])
    def read_all(self, request):
        return Response({"updated": self.get_queryset().filter(is_read=False).update(is_read=True)})


class LiveClassViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = s.LiveClassSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        u = self.request.user
        qs = LiveClass.objects.select_related("course")
        if u.is_platform_admin:
            return qs
        if u.is_teacher:
            return qs.filter(Q(teacher=u) | Q(course__teacher=u)).distinct()
        return qs.filter(course__enrollments__student=u, course__enrollments__status__in=CourseEnrollment.ACTIVE_STATUSES).distinct()


class LessonViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = s.LessonSerializer

    def get_queryset(self):
        u = self.request.user
        if u.is_platform_admin:
            return Lesson.objects.all()
        return Lesson.objects.filter(
            Q(course__in=managed_courses(u)) if u.is_teacher else
            Q(is_published=True, course__enrollments__student=u, course__enrollments__status__in=CourseEnrollment.ACTIVE_STATUSES)
        ).distinct()
