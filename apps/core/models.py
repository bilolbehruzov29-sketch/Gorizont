from django.db import models
from django.utils.translation import gettext_lazy as _


class PlatformSettings(models.Model):
    """Singleton with platform-wide configuration editable by the Super Admin."""

    site_name = models.CharField(max_length=100, default="Горизонт")
    tagline = models.CharField(max_length=200, default="Учись без границ")
    auto_approve_enrollments = models.BooleanField(
        _("Автоматически подтверждать запись на курсы"), default=False
    )
    allow_self_registration = models.BooleanField(_("Разрешить самостоятельную регистрацию учеников"), default=True)
    allow_teacher_course_creation = models.BooleanField(_("Учителя могут создавать курсы"), default=True)
    allow_class_recording = models.BooleanField(_("Разрешить запись онлайн-уроков (с согласия участников)"), default=True)
    ai_daily_message_limit = models.PositiveIntegerField(_("Лимит сообщений AI в день на пользователя"), default=100)
    support_email = models.EmailField(blank=True)
    announcement_banner = models.CharField(max_length=300, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Platform settings"
        verbose_name_plural = "Platform settings"

    def __str__(self):
        return self.site_name

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj
