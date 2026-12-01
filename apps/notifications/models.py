from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class Notification(models.Model):
    class Kind(models.TextChoices):
        ASSIGNMENT = "assignment", _("Новое задание")
        GRADE = "grade", _("Новая оценка")
        CLASS_UPCOMING = "class_upcoming", _("Предстоящее занятие")
        CLASS_RESCHEDULED = "class_rescheduled", _("Перенос урока")
        CLASS_STARTED = "class_started", _("Урок начался")
        MESSAGE = "message", _("Новое сообщение")
        ENROLLMENT = "enrollment", _("Запись на курс")
        MATERIAL = "material", _("Новые материалы курса")
        ANNOUNCEMENT = "announcement", _("Объявление")
        ACHIEVEMENT = "achievement", _("Достижение")
        SYSTEM = "system", _("Системное")

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=32, choices=Kind.choices, default=Kind.SYSTEM)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    url = models.CharField(max_length=300, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class Message(models.Model):
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sent_messages")
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="received_messages")
    body = models.TextField(max_length=5000)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at"]


class Announcement(models.Model):
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="announcements")
    group = models.ForeignKey("courses.StudyGroup", null=True, blank=True, on_delete=models.CASCADE, related_name="announcements")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="announcements")
    title = models.CharField(_("Заголовок"), max_length=200)
    body = models.TextField(_("Текст"))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title
