import uuid

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _


class Achievement(models.Model):
    class Criterion(models.TextChoices):
        LESSONS_COMPLETED = "lessons_completed", _("Пройдено уроков")
        COURSES_COMPLETED = "courses_completed", _("Завершено курсов")
        ASSIGNMENTS_SUBMITTED = "assignments_submitted", _("Сдано заданий")
        EXAMS_PASSED = "exams_passed", _("Сдано тестов")
        PERFECT_EXAMS = "perfect_exams", _("Тестов на 100%")
        AI_QUESTIONS = "ai_questions", _("Вопросов AI Teacher")
        VIDEOS_WATCHED = "videos_watched", _("Просмотрено видео")
        LIVE_CLASSES = "live_classes", _("Посещено онлайн-уроков")
        STREAK_DAYS = "streak_days", _("Дней подряд")

    code = models.SlugField(unique=True)
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=255)
    icon = models.CharField(max_length=50, default="bi-trophy")
    color = models.CharField(max_length=7, default="#f59e0b")
    criterion = models.CharField(max_length=32, choices=Criterion.choices)
    threshold = models.PositiveIntegerField(default=1)
    xp_reward = models.PositiveIntegerField(default=50)

    class Meta:
        ordering = ["criterion", "threshold"]

    def __str__(self):
        return self.name


class UserAchievement(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="achievements")
    achievement = models.ForeignKey(Achievement, on_delete=models.CASCADE, related_name="awarded")
    awarded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "achievement")]
        ordering = ["-awarded_at"]


class Certificate(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="certificates")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="certificates")
    serial = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    final_percent = models.PositiveSmallIntegerField(default=0)
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    issued_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("student", "course")]
        ordering = ["-issued_at"]

    def __str__(self):
        return f"Certificate {self.serial} — {self.student} / {self.course}"

    def get_absolute_url(self):
        return reverse("gamification:certificate", args=[self.serial])
