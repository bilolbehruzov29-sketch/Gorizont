from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.validators import validate_image_file


def avatar_upload_to(instance, filename):
    return f"public/avatars/{instance.pk or 'new'}/{filename}"


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", _("Администратор")
        TEACHER = "teacher", _("Преподаватель «Горизонт»")
        SCHOOL_TEACHER = "school_teacher", _("Школьный учитель")
        STUDENT = "student", _("Ученик")

    class Language(models.TextChoices):
        RU = "ru", "Русский"
        EN = "en", "English"
        TG = "tg", "Тоҷикӣ"

    email = models.EmailField(_("Email"), unique=True)
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.STUDENT, db_index=True)
    avatar = models.ImageField(upload_to=avatar_upload_to, blank=True, validators=[validate_image_file])
    phone = models.CharField(max_length=32, blank=True)
    bio = models.TextField(blank=True, max_length=2000)
    preferred_language = models.CharField(max_length=5, choices=Language.choices, default=Language.RU)
    blocked_reason = models.CharField(max_length=255, blank=True)
    last_activity = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["first_name", "last_name", "username"]

    def __str__(self):
        return self.get_full_name() or self.username

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def initials(self):
        name = self.display_name.split()
        return "".join(p[0] for p in name[:2]).upper() or "?"

    @property
    def is_platform_admin(self):
        return self.is_superuser or self.role == self.Role.ADMIN

    @property
    def is_teacher(self):
        return self.role == self.Role.TEACHER

    @property
    def is_student(self):
        return self.role == self.Role.STUDENT

    @property
    def is_instructor(self):
        """Горизонт course instructor (LEARNING environment)."""
        return self.role == self.Role.TEACHER

    @property
    def school_teacher(self):
        """SchoolTeacher record linked to this account (SCHOOL environment), if any."""
        if not hasattr(self, "_school_teacher_cache"):
            from apps.school.models import SchoolTeacher

            self._school_teacher_cache = SchoolTeacher.objects.filter(user=self).select_related("school").first() if self.pk else None
        return self._school_teacher_cache

    def touch(self):
        User.objects.filter(pk=self.pk).update(last_activity=timezone.now())


class StudentProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="student_profile")
    student_code = models.CharField(max_length=32, blank=True)
    grade_level = models.CharField(_("Класс / курс"), max_length=64, blank=True)
    parent_contact = models.CharField(max_length=255, blank=True)
    learning_goals = models.TextField(blank=True)
    xp = models.PositiveIntegerField(default=0)
    streak_days = models.PositiveIntegerField(default=0)
    last_study_date = models.DateField(null=True, blank=True)

    def __str__(self):
        return f"StudentProfile({self.user})"

    def register_study_day(self, day=None):
        day = day or timezone.localdate()
        if self.last_study_date == day:
            return
        if self.last_study_date and (day - self.last_study_date).days == 1:
            self.streak_days += 1
        else:
            self.streak_days = 1
        self.last_study_date = day
        self.save(update_fields=["streak_days", "last_study_date"])


class TeacherProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="teacher_profile")
    specialization = models.CharField(max_length=255, blank=True)
    qualification = models.CharField(max_length=255, blank=True)
    experience_years = models.PositiveSmallIntegerField(default=0)
    subjects = models.ManyToManyField("courses.CourseCategory", blank=True, related_name="teachers")

    def __str__(self):
        return f"TeacherProfile({self.user})"


class AuditLog(models.Model):
    actor = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_logs")
    action = models.CharField(max_length=64, db_index=True)
    target_type = models.CharField(max_length=64, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    description = models.CharField(max_length=500)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action}"
