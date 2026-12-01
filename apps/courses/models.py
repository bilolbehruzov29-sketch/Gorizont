import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _

from apps.core.validators import validate_document_file, validate_image_file


def unique_slug(instance, value, field="slug"):
    base = slugify(value, allow_unicode=False)[:60] or uuid.uuid4().hex[:8]
    slug, n = base, 2
    Model = instance.__class__
    while Model.objects.filter(**{field: slug}).exclude(pk=instance.pk).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug


class CourseCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=110, unique=True, blank=True)
    description = models.TextField(blank=True)
    icon = models.CharField(max_length=50, default="bi-book", help_text="Bootstrap Icons class")
    color = models.CharField(max_length=7, default="#5b5bf7")

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "Course categories"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(self, self.name)
        super().save(*args, **kwargs)


def cover_upload_to(instance, filename):
    return f"public/covers/{uuid.uuid4().hex}{filename[filename.rfind('.'):]}"


class Course(models.Model):
    class Level(models.TextChoices):
        BEGINNER = "beginner", _("Начальный")
        INTERMEDIATE = "intermediate", _("Средний")
        ADVANCED = "advanced", _("Продвинутый")

    class Status(models.TextChoices):
        OPEN = "open", _("Открыт для записи")
        CLOSED = "closed", _("Запись закрыта")
        IN_PROGRESS = "in_progress", _("Идёт обучение")
        COMPLETED = "completed", _("Завершён")

    class EnrollmentMode(models.TextChoices):
        PLATFORM = "platform", _("Как в настройках платформы")
        AUTO = "auto", _("Автоматическая запись")
        APPROVAL = "approval", _("Требуется подтверждение")

    title = models.CharField(_("Название"), max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    short_description = models.CharField(_("Краткое описание"), max_length=300, blank=True)
    description = models.TextField(_("Описание"))
    cover = models.ImageField(_("Обложка"), upload_to=cover_upload_to, blank=True, validators=[validate_image_file])
    category = models.ForeignKey(CourseCategory, on_delete=models.PROTECT, related_name="courses", verbose_name=_("Категория"))
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="taught_courses",
        limit_choices_to={"role": "teacher"}, verbose_name=_("Учитель"),
    )
    assistants = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="assisted_courses",
        limit_choices_to={"role": "teacher"},
    )
    duration_weeks = models.PositiveSmallIntegerField(_("Продолжительность (недель)"), default=8)
    level = models.CharField(_("Уровень"), max_length=16, choices=Level.choices, default=Level.BEGINNER)
    language = models.CharField(_("Язык обучения"), max_length=5, default="ru")
    schedule_text = models.CharField(_("Расписание"), max_length=200, blank=True, help_text=_("Например: Пн, Ср 18:00"))
    max_students = models.PositiveIntegerField(_("Максимум учеников"), default=30)
    status = models.CharField(_("Статус"), max_length=16, choices=Status.choices, default=Status.OPEN, db_index=True)
    enrollment_mode = models.CharField(_("Режим записи"), max_length=16, choices=EnrollmentMode.choices, default=EnrollmentMode.PLATFORM)
    start_date = models.DateField(_("Дата начала"), null=True, blank=True)
    end_date = models.DateField(_("Дата окончания"), null=True, blank=True)
    is_published = models.BooleanField(_("Опубликован"), default=True)
    learning_outcomes = models.TextField(_("Чему научатся ученики"), blank=True, help_text=_("Каждый результат с новой строки"))
    requirements = models.TextField(_("Требования к ученику"), blank=True)
    price = models.DecimalField(_("Цена"), max_digits=10, decimal_places=2, default=0,
                                help_text=_("0 — бесплатный курс. Онлайн-оплата пока не подключена: платные записи подтверждает администратор."))
    currency = models.CharField(_("Валюта"), max_length=3, default="TJS")
    students = models.ManyToManyField(
        settings.AUTH_USER_MODEL, through="CourseEnrollment", related_name="enrolled_courses",
        through_fields=("course", "student"),
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug(self, self.title)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("courses:detail", args=[self.slug])

    # --- access helpers (used by views AND the API; never trust the template alone) ---
    @property
    def is_free(self):
        return not self.price

    @property
    def outcomes_list(self):
        return [line.strip("•- \t") for line in self.learning_outcomes.splitlines() if line.strip()]

    def can_manage(self, user):
        if not user.is_authenticated:
            return False
        return user.is_platform_admin or self.teacher_id == user.id or self.assistants.filter(pk=user.pk).exists()

    def is_enrolled(self, user):
        if not user.is_authenticated:
            return False
        return self.enrollments.filter(student=user, status__in=CourseEnrollment.ACTIVE_STATUSES).exists()

    def can_view_content(self, user):
        return self.can_manage(user) or self.is_enrolled(user)

    @property
    def lessons_count(self):
        return self.lessons.filter(is_published=True).count()

    @property
    def active_enrollments(self):
        return self.enrollments.filter(status__in=CourseEnrollment.ACTIVE_STATUSES)

    @property
    def seats_taken(self):
        return self.enrollments.filter(status__in=[*CourseEnrollment.ACTIVE_STATUSES, CourseEnrollment.Status.PENDING]).count()

    @property
    def seats_left(self):
        return max(self.max_students - self.seats_taken, 0)

    @property
    def accepts_enrollment(self):
        return self.is_published and self.status == self.Status.OPEN and self.seats_left > 0

    def requires_approval(self):
        if not self.is_free:
            return True  # no payment provider yet: an administrator confirms payment manually
        if self.enrollment_mode == self.EnrollmentMode.AUTO:
            return False
        if self.enrollment_mode == self.EnrollmentMode.APPROVAL:
            return True
        from apps.core.models import PlatformSettings

        return not PlatformSettings.load().auto_approve_enrollments


class StudyGroup(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="groups")
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["course", "name"]
        unique_together = [("course", "name")]

    def __str__(self):
        return f"{self.course.title} — {self.name}"

    @property
    def students(self):
        from apps.accounts.models import User

        return User.objects.filter(
            enrollments__group=self, enrollments__status__in=CourseEnrollment.ACTIVE_STATUSES
        )


class CourseEnrollment(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", _("Ожидает подтверждения")
        APPROVED = "approved", _("Подтверждена")
        REJECTED = "rejected", _("Отклонена")
        CANCELLED = "cancelled", _("Отменена")
        COMPLETED = "completed", _("Курс пройден")

    ACTIVE_STATUSES = ("approved", "completed")

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="enrollments")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="enrollments")
    group = models.ForeignKey(StudyGroup, null=True, blank=True, on_delete=models.SET_NULL, related_name="enrollments")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    completed_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=255, blank=True)
    payment_status = models.CharField(max_length=16, default="not_required", choices=[
        ("not_required", _("Не требуется")), ("pending", _("Ожидает оплаты")), ("paid", _("Оплачено")), ("waived", _("Освобождён от оплаты"))])

    class Meta:
        unique_together = [("course", "student")]
        ordering = ["-requested_at"]

    def __str__(self):
        return f"{self.student} → {self.course} ({self.status})"

    @property
    def is_active(self):
        return self.status in self.ACTIVE_STATUSES

    def progress_percent(self):
        total = self.course.lessons.filter(is_published=True).count()
        if not total:
            return 0
        done = LearningProgress.objects.filter(
            student=self.student, lesson__course=self.course, lesson__is_published=True, completed=True
        ).count()
        return round(done * 100 / total)


class Lesson(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="lessons")
    title = models.CharField(_("Название"), max_length=200)
    order = models.PositiveIntegerField(_("Порядок"), default=0)
    summary = models.CharField(_("Кратко"), max_length=300, blank=True)
    content = models.TextField(_("Содержание урока"), blank=True)
    video_url = models.URLField(_("Видео (YouTube)"), blank=True)
    duration_minutes = models.PositiveSmallIntegerField(_("Длительность, мин"), default=45)
    is_published = models.BooleanField(_("Опубликован"), default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["course", "order", "id"]

    def __str__(self):
        return f"{self.course.title}: {self.title}"

    def get_absolute_url(self):
        return reverse("courses:lesson", args=[self.course.slug, self.pk])

    @property
    def youtube_id(self):
        from apps.ai_tutor.youtube import extract_video_id

        return extract_video_id(self.video_url) if self.video_url else None


def material_upload_to(instance, filename):
    return f"private/materials/{uuid.uuid4().hex}/{filename}"


class LessonMaterial(models.Model):
    class Kind(models.TextChoices):
        PDF = "pdf", "PDF"
        PRESENTATION = "presentation", _("Презентация")
        DOCUMENT = "document", _("Документ")
        LINK = "link", _("Ссылка")
        OTHER = "other", _("Другое")

    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="materials")
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.DOCUMENT)
    file = models.FileField(upload_to=material_upload_to, blank=True, validators=[validate_document_file])
    url = models.URLField(blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return self.title


class LearningProgress(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="learning_progress")
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="progress")
    completed = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True, blank=True)
    first_opened_at = models.DateTimeField(auto_now_add=True)
    last_opened_at = models.DateTimeField(auto_now=True)
    time_spent_seconds = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = [("student", "lesson")]
        ordering = ["-last_opened_at"]

    def mark_completed(self):
        if not self.completed:
            self.completed = True
            self.completed_at = timezone.now()
            self.save(update_fields=["completed", "completed_at", "last_opened_at"])


class FavoriteCourse(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="favorite_courses")
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="favorited_by")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "course")]


def visible_courses_for(user):
    """Catalog visibility: published courses for everyone; managers see their own drafts."""
    qs = Course.objects.select_related("category", "teacher")
    if user.is_authenticated and user.is_platform_admin:
        return qs
    if user.is_authenticated and user.is_teacher:
        return qs.filter(Q(is_published=True) | Q(teacher=user) | Q(assistants=user)).distinct()
    return qs.filter(is_published=True)
