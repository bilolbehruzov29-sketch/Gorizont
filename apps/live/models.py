import uuid
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class LiveClass(models.Model):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", _("Запланирован")
        LIVE = "live", _("Идёт сейчас")
        ENDED = "ended", _("Завершён")
        CANCELLED = "cancelled", _("Отменён")

    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="live_classes")
    group = models.ForeignKey("courses.StudyGroup", null=True, blank=True, on_delete=models.SET_NULL, related_name="live_classes")
    lesson = models.ForeignKey("courses.Lesson", null=True, blank=True, on_delete=models.SET_NULL, related_name="live_classes")
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="hosted_classes")
    title = models.CharField(_("Тема"), max_length=200)
    description = models.TextField(_("Описание"), blank=True)
    scheduled_start = models.DateTimeField(_("Начало"), db_index=True)
    duration_minutes = models.PositiveSmallIntegerField(_("Длительность, мин"), default=60)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SCHEDULED, db_index=True)
    room_code = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    recording_allowed = models.BooleanField(_("Разрешить запись (при согласии всех участников)"), default=False)
    students_can_draw = models.BooleanField(_("Ученики могут рисовать на доске"), default=False)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    rescheduled_from = models.DateTimeField(null=True, blank=True)
    reminder_sent = models.BooleanField(default=False)
    whiteboard = models.JSONField(default=list, blank=True)  # list of strokes / ops, replayed for late joiners
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["scheduled_start"]

    def __str__(self):
        return f"{self.title} ({self.scheduled_start:%Y-%m-%d %H:%M})"

    def get_absolute_url(self):
        return reverse("live:detail", args=[self.pk])

    @property
    def scheduled_end(self):
        return self.scheduled_start + timedelta(minutes=self.duration_minutes)

    @property
    def is_joinable_time(self):
        now = timezone.now()
        return self.status == self.Status.LIVE or (
            self.status == self.Status.SCHEDULED and self.scheduled_start - timedelta(minutes=15) <= now <= self.scheduled_end
        )

    def can_host(self, user):
        return user.is_authenticated and (user.is_platform_admin or user.id == self.teacher_id)

    def can_join(self, user):
        """Only the host, admins and approved students of the course/group may enter the room."""
        if not user.is_authenticated or not user.is_active:
            return False
        if self.can_host(user):
            return True
        if self.status in (self.Status.CANCELLED, self.Status.ENDED):
            return False
        if self.participants.filter(user=user, is_removed=True).exists():
            return False
        qs = self.course.enrollments.filter(student=user, status__in=("approved", "completed"))
        if self.group_id:
            qs = qs.filter(group_id=self.group_id)
        return qs.exists()

    def invited_students(self):
        from apps.accounts.models import User

        qs = User.objects.filter(enrollments__course=self.course, enrollments__status__in=("approved", "completed"))
        if self.group_id:
            qs = qs.filter(enrollments__group_id=self.group_id)
        return qs.distinct()


class LiveClassParticipant(models.Model):
    live_class = models.ForeignKey(LiveClass, on_delete=models.CASCADE, related_name="participants")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="live_participations")
    joined_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)
    left_at = models.DateTimeField(null=True, blank=True)
    is_online = models.BooleanField(default=False)
    connections = models.PositiveSmallIntegerField(default=0)
    is_removed = models.BooleanField(default=False)
    recording_consent = models.BooleanField(null=True)
    total_seconds = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = [("live_class", "user")]

    def __str__(self):
        return f"{self.user} @ {self.live_class}"


class LiveChatMessage(models.Model):
    live_class = models.ForeignKey(LiveClass, on_delete=models.CASCADE, related_name="chat_messages")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    text = models.CharField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


def recording_upload_to(instance, filename):
    return f"private/recordings/{instance.live_class_id}/{uuid.uuid4().hex}.webm"


class LiveRecording(models.Model):
    live_class = models.ForeignKey(LiveClass, on_delete=models.CASCADE, related_name="recordings")
    file = models.FileField(upload_to=recording_upload_to)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    consented_user_ids = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
