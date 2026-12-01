import uuid
from datetime import timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.validators import validate_document_file


def assignment_upload_to(instance, filename):
    return f"private/assignments/{uuid.uuid4().hex}/{filename}"


def submission_upload_to(instance, filename):
    return f"private/submissions/{instance.assignment_id}/{uuid.uuid4().hex}/{filename}"


class Assignment(models.Model):
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="assignments")
    lesson = models.ForeignKey("courses.Lesson", null=True, blank=True, on_delete=models.SET_NULL, related_name="assignments")
    groups = models.ManyToManyField("courses.StudyGroup", blank=True, related_name="assignments",
                                    help_text=_("Пусто — для всех учеников курса"))
    title = models.CharField(_("Название"), max_length=200)
    description = models.TextField(_("Описание задания"))
    attachment = models.FileField(_("Файл задания"), upload_to=assignment_upload_to, blank=True, validators=[validate_document_file])
    due_date = models.DateTimeField(_("Срок сдачи"), db_index=True)
    max_score = models.PositiveSmallIntegerField(_("Максимальный балл"), default=100)
    allow_late = models.BooleanField(_("Принимать после срока"), default=True)
    is_published = models.BooleanField(_("Опубликовано"), default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    reminder_sent = models.BooleanField(default=False)

    class Meta:
        ordering = ["due_date"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("assessments:assignment_detail", args=[self.pk])

    @property
    def is_overdue(self):
        return timezone.now() > self.due_date

    def is_assigned_to(self, user):
        qs = self.course.enrollments.filter(student=user, status__in=("approved", "completed"))
        if not qs.exists():
            return False
        group_ids = list(self.groups.values_list("id", flat=True))
        if not group_ids:
            return True
        return qs.filter(group_id__in=group_ids).exists()

    def assigned_students(self):
        from apps.accounts.models import User

        qs = User.objects.filter(enrollments__course=self.course, enrollments__status__in=("approved", "completed"))
        group_ids = list(self.groups.values_list("id", flat=True))
        if group_ids:
            qs = qs.filter(enrollments__group_id__in=group_ids)
        return qs.distinct()


class AssignmentSubmission(models.Model):
    class Status(models.TextChoices):
        SUBMITTED = "submitted", _("На проверке")
        GRADED = "graded", _("Проверено")
        RETURNED = "returned", _("Возвращено на доработку")

    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name="submissions")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="submissions")
    text = models.TextField(_("Ответ"), blank=True)
    file = models.FileField(_("Файл"), upload_to=submission_upload_to, blank=True, validators=[validate_document_file])
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SUBMITTED, db_index=True)
    is_late = models.BooleanField(default=False)
    submitted_at = models.DateTimeField(default=timezone.now)
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    feedback = models.TextField(_("Комментарий учителя"), blank=True)
    graded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    graded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("assignment", "student")]
        ordering = ["-submitted_at"]

    def __str__(self):
        return f"{self.student} — {self.assignment}"


class Exam(models.Model):
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="exams")
    groups = models.ManyToManyField("courses.StudyGroup", blank=True, related_name="exams")
    title = models.CharField(_("Название"), max_length=200)
    description = models.TextField(_("Инструкция"), blank=True)
    time_limit_minutes = models.PositiveSmallIntegerField(_("Время, мин (0 — без ограничения)"), default=30)
    available_from = models.DateTimeField(_("Доступен с"), default=timezone.now)
    available_until = models.DateTimeField(_("Доступен до"), null=True, blank=True)
    max_attempts = models.PositiveSmallIntegerField(_("Попыток"), default=1)
    pass_percent = models.PositiveSmallIntegerField(_("Проходной балл, %"), default=60,
                                                    validators=[MinValueValidator(0), MaxValueValidator(100)])
    show_correct_answers = models.BooleanField(_("Показывать правильные ответы после сдачи"), default=True)
    is_published = models.BooleanField(_("Опубликован"), default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["available_from"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("assessments:exam_detail", args=[self.pk])

    @property
    def max_score(self):
        return sum(q.points for q in self.questions.all())

    def is_open(self):
        now = timezone.now()
        return self.is_published and self.available_from <= now and (not self.available_until or now <= self.available_until)

    def is_assigned_to(self, user):
        qs = self.course.enrollments.filter(student=user, status__in=("approved", "completed"))
        group_ids = list(self.groups.values_list("id", flat=True))
        if group_ids:
            qs = qs.filter(group_id__in=group_ids)
        return qs.exists()


class Question(models.Model):
    class Kind(models.TextChoices):
        SINGLE = "single", _("Один вариант")
        MULTIPLE = "multiple", _("Несколько вариантов")
        TEXT = "text", _("Свободный ответ")

    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="questions")
    text = models.TextField(_("Вопрос"))
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.SINGLE)
    points = models.PositiveSmallIntegerField(default=1)
    order = models.PositiveIntegerField(default=0)
    reference_answer = models.CharField(
        _("Эталонный ответ (для автопроверки свободного ответа, необязательно)"), max_length=500, blank=True
    )
    explanation = models.TextField(_("Пояснение"), blank=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.text[:80]


class Answer(models.Model):
    """An answer option of a choice question."""

    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="answers")
    text = models.CharField(max_length=500)
    is_correct = models.BooleanField(default=False)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.text


class ExamAttempt(models.Model):
    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", _("В процессе")
        SUBMITTED = "submitted", _("Ожидает проверки")
        GRADED = "graded", _("Оценено")

    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="attempts")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="exam_attempts")
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.IN_PROGRESS)
    score = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    max_score = models.DecimalField(max_digits=7, decimal_places=2, default=0)
    auto_submitted = models.BooleanField(default=False)

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"{self.student} — {self.exam} ({self.status})"

    @property
    def deadline(self):
        if not self.exam.time_limit_minutes:
            return None
        return self.started_at + timedelta(minutes=self.exam.time_limit_minutes)

    @property
    def is_expired(self):
        # 30 seconds grace for network latency
        return bool(self.deadline and timezone.now() > self.deadline + timedelta(seconds=30))

    @property
    def percent(self):
        return round(float(self.score) * 100 / float(self.max_score)) if self.max_score else 0

    @property
    def passed(self):
        return self.status == self.Status.GRADED and self.percent >= self.exam.pass_percent


class AttemptAnswer(models.Model):
    attempt = models.ForeignKey(ExamAttempt, on_delete=models.CASCADE, related_name="answers")
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    selected = models.ManyToManyField(Answer, blank=True)
    text_answer = models.TextField(blank=True)
    is_correct = models.BooleanField(null=True)
    points_awarded = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    teacher_comment = models.CharField(max_length=500, blank=True)

    class Meta:
        unique_together = [("attempt", "question")]


class Grade(models.Model):
    class Source(models.TextChoices):
        ASSIGNMENT = "assignment", _("Задание")
        EXAM = "exam", _("Тест")
        MANUAL = "manual", _("Учитель")

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="grades")
    course = models.ForeignKey("courses.Course", on_delete=models.CASCADE, related_name="grades")
    title = models.CharField(max_length=200)
    source = models.CharField(max_length=16, choices=Source.choices, default=Source.MANUAL)
    score = models.DecimalField(max_digits=7, decimal_places=2)
    max_score = models.DecimalField(max_digits=7, decimal_places=2, default=100)
    submission = models.OneToOneField(AssignmentSubmission, null=True, blank=True, on_delete=models.CASCADE, related_name="grade")
    attempt = models.OneToOneField(ExamAttempt, null=True, blank=True, on_delete=models.CASCADE, related_name="grade")
    comment = models.TextField(blank=True)
    graded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.student}: {self.title} {self.score}/{self.max_score}"

    @property
    def percent(self):
        return round(float(self.score) * 100 / float(self.max_score)) if self.max_score else 0
