"""SCHOOL environment: the student's real school life.

Every record carries a `source` so the UI can always tell where data came from:
  edonish — synchronised through an official eDonish integration (none exists publicly yet)
  school  — entered in Горизонт by the school's own staff
  import  — imported from an authorised file (CSV) by the student or an administrator
  manual  — added by the student personally (visible only to that student)
"""
import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.validators import validate_document_file, validate_image_file


class Source(models.TextChoices):
    EDONISH = "edonish", _("eDonish (синхронизация)")
    SCHOOL = "school", _("Школа")
    IMPORT = "import", _("Импорт файла")
    MANUAL = "manual", _("Добавлено вручную")


class InstructionLanguage(models.TextChoices):
    TG = "tg", _("Таджикский")
    RU = "ru", _("Русский")
    EN = "en", _("Английский")
    UZ = "uz", _("Узбекский")


def current_academic_year():
    today = timezone.localdate()
    start = today.year if today.month >= 8 else today.year - 1
    return f"{start}-{start + 1}"


def school_logo_to(instance, filename):
    return f"public/schools/{uuid.uuid4().hex}{filename[filename.rfind('.'):]}"


class School(models.Model):
    name = models.CharField(_("Название"), max_length=200)
    short_name = models.CharField(_("Краткое название"), max_length=80, blank=True)
    city = models.CharField(_("Город"), max_length=100, default="Душанбе")
    address = models.CharField(_("Адрес"), max_length=255, blank=True)
    logo = models.ImageField(_("Логотип"), upload_to=school_logo_to, blank=True, validators=[validate_image_file])
    language = models.CharField(_("Основной язык обучения"), max_length=5, choices=InstructionLanguage.choices, default="tg")
    edonish_school_id = models.CharField(_("ID школы в eDonish"), max_length=64, blank=True)
    website = models.URLField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.short_name or self.name


class Curriculum(models.Model):
    """An education programme/standard used to match textbooks (e.g. national standard, Tajik-medium)."""

    name = models.CharField(_("Название"), max_length=200)
    language = models.CharField(_("Язык обучения"), max_length=5, choices=InstructionLanguage.choices)
    grade_from = models.PositiveSmallIntegerField(default=1)
    grade_to = models.PositiveSmallIntegerField(default=11)
    is_official = models.BooleanField(_("Официальная программа"), default=False)
    source_url = models.URLField(_("Источник"), blank=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["language", "name"]
        verbose_name_plural = "Curricula"

    def __str__(self):
        return self.name


class SchoolSubject(models.Model):
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="subjects")
    name = models.CharField(_("Предмет"), max_length=120)
    code = models.SlugField(_("Код"), max_length=60, help_text=_("Нормализованное имя предмета для подбора учебников, напр. algebra"))
    description = models.TextField(_("Описание"), blank=True)
    icon = models.CharField(max_length=40, default="bi-journal")
    color = models.CharField(max_length=7, default="#38bdf8")

    class Meta:
        ordering = ["name"]
        unique_together = [("school", "name")]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("school:subject", args=[self.pk])


class SchoolTeacher(models.Model):
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="teachers")
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="school_teacher_record",
                                help_text=_("Аккаунт «Горизонт», если учитель пользуется платформой"))
    full_name = models.CharField(_("ФИО"), max_length=150)
    subjects = models.ManyToManyField(SchoolSubject, blank=True, related_name="teachers")
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=32, blank=True)
    external_id = models.CharField(max_length=64, blank=True)
    source = models.CharField(max_length=16, choices=Source.choices, default=Source.SCHOOL)

    class Meta:
        ordering = ["full_name"]

    def __str__(self):
        return self.full_name


class SchoolClass(models.Model):
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="classes")
    grade = models.PositiveSmallIntegerField(_("Класс (параллель)"), validators=[MinValueValidator(1), MaxValueValidator(12)])
    letter = models.CharField(_("Литера"), max_length=3, blank=True)
    academic_year = models.CharField(_("Учебный год"), max_length=9, default=current_academic_year)
    language = models.CharField(_("Язык обучения"), max_length=5, choices=InstructionLanguage.choices, default="tg")
    curriculum = models.ForeignKey(Curriculum, null=True, blank=True, on_delete=models.SET_NULL, related_name="classes", verbose_name=_("Программа"))
    homeroom_teacher = models.ForeignKey(SchoolTeacher, null=True, blank=True, on_delete=models.SET_NULL, related_name="homeroom_classes",
                                         verbose_name=_("Классный руководитель"))

    class Meta:
        ordering = ["school", "-academic_year", "grade", "letter"]
        unique_together = [("school", "grade", "letter", "academic_year")]

    def __str__(self):
        return f"{self.grade}{self.letter} · {self.academic_year}"


class ClassSubject(models.Model):
    """Who teaches which subject in which class (teaching load)."""

    school_class = models.ForeignKey(SchoolClass, on_delete=models.CASCADE, related_name="class_subjects")
    subject = models.ForeignKey(SchoolSubject, on_delete=models.CASCADE, related_name="class_subjects")
    teacher = models.ForeignKey(SchoolTeacher, null=True, blank=True, on_delete=models.SET_NULL, related_name="class_subjects")
    hours_per_week = models.PositiveSmallIntegerField(default=2)

    class Meta:
        unique_together = [("school_class", "subject")]

    def __str__(self):
        return f"{self.school_class} — {self.subject}"


class SchoolStudentProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="school_profile")
    school = models.ForeignKey(School, null=True, blank=True, on_delete=models.SET_NULL, related_name="students")
    school_class = models.ForeignKey(SchoolClass, null=True, blank=True, on_delete=models.SET_NULL, related_name="students")
    external_id = models.CharField(_("ID ученика в eDonish"), max_length=64, blank=True)
    confirmed_by_student = models.BooleanField(_("Данные о школе подтверждены учеником"), default=False)
    confirmed_by_school = models.BooleanField(_("Подтверждено школой / администратором"), default=False)
    source = models.CharField(max_length=16, choices=Source.choices, default=Source.MANUAL)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"SchoolProfile({self.user})"

    @property
    def is_complete(self):
        return bool(self.school_id and self.school_class_id)


class _OwnedRecord(models.Model):
    """Common fields: provenance and optional private owner (for imported/manual student data)."""

    source = models.CharField(max_length=16, choices=Source.choices, default=Source.SCHOOL, db_index=True)
    external_id = models.CharField(max_length=80, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="+",
                              help_text=_("Если задано — запись личная (импорт/вручную) и видна только этому ученику"))
    sync = models.ForeignKey("SchoolSyncHistory", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class SchoolGrade(_OwnedRecord):
    class Kind(models.TextChoices):
        LESSON = "lesson", _("Текущая")
        TEST = "test", _("Контрольная")
        QUARTER = "quarter", _("Четвертная")
        SEMESTER = "semester", _("Полугодовая")
        YEAR = "year", _("Годовая")
        EXAM = "exam", _("Экзамен")

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="school_grades")
    subject = models.ForeignKey(SchoolSubject, on_delete=models.CASCADE, related_name="grades")
    teacher = models.ForeignKey(SchoolTeacher, null=True, blank=True, on_delete=models.SET_NULL, related_name="grades")
    value = models.DecimalField(_("Оценка"), max_digits=4, decimal_places=1, validators=[MinValueValidator(0)])
    scale_max = models.PositiveSmallIntegerField(_("Шкала (макс.)"), default=5)
    date = models.DateField(_("Дата"), default=timezone.localdate)
    kind = models.CharField(_("Тип"), max_length=16, choices=Kind.choices, default=Kind.LESSON)
    comment = models.CharField(_("Комментарий"), max_length=255, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        indexes = [models.Index(fields=["student", "subject", "date"])]
        constraints = [models.UniqueConstraint(fields=["source", "external_id", "student"], condition=~Q(external_id=""), name="uniq_grade_external")]

    def __str__(self):
        return f"{self.student} {self.subject}: {self.value}"

    @property
    def percent(self):
        return round(float(self.value) * 100 / self.scale_max) if self.scale_max else 0


def homework_attachment_to(instance, filename):
    return f"private/school/homework/{uuid.uuid4().hex}/{filename}"


class SchoolHomework(_OwnedRecord):
    class Kind(models.TextChoices):
        HOMEWORK = "homework", _("Домашняя работа")
        CLASSWORK = "classwork", _("Классная работа")

    kind = models.CharField(_("Вид работы"), max_length=16, choices=Kind.choices, default=Kind.HOMEWORK)
    school_class = models.ForeignKey(SchoolClass, null=True, blank=True, on_delete=models.CASCADE, related_name="homework")
    subject = models.ForeignKey(SchoolSubject, on_delete=models.CASCADE, related_name="homework")
    teacher = models.ForeignKey(SchoolTeacher, null=True, blank=True, on_delete=models.SET_NULL, related_name="homework")
    title = models.CharField(_("Задание"), max_length=255)
    description = models.TextField(_("Описание"), blank=True)
    issue_date = models.DateField(_("Выдано"), default=timezone.localdate)
    due_date = models.DateField(_("Срок"))
    attachment = models.FileField(_("Файл"), upload_to=homework_attachment_to, blank=True, validators=[validate_document_file])

    class Meta:
        ordering = ["due_date", "id"]
        indexes = [models.Index(fields=["school_class", "due_date"])]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("school:homework_detail", args=[self.pk])


def homework_work_to(instance, filename):
    return f"private/school/work/{instance.student_id}/{uuid.uuid4().hex}/{filename}"


class HomeworkProgress(models.Model):
    """The student's personal tracking of a school assignment (never sent to eDonish)."""

    class Status(models.TextChoices):
        NEW = "new", _("Новое")
        IN_PROGRESS = "in_progress", _("В процессе")
        COMPLETED = "completed", _("Выполнено")

    homework = models.ForeignKey(SchoolHomework, on_delete=models.CASCADE, related_name="progress")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="homework_progress")
    status = models.CharField(_("Статус"), max_length=16, choices=Status.choices, default=Status.NEW)
    note = models.TextField(_("Личные заметки"), blank=True, max_length=5000, help_text=_("Видны только вам"))
    answer = models.TextField(_("Ответ учителю"), blank=True, max_length=5000, help_text=_("Учитель увидит ответ и файл после сдачи"))
    work_file = models.FileField(_("Файл с работой"), upload_to=homework_work_to, blank=True, validators=[validate_document_file])
    completed_at = models.DateTimeField(null=True, blank=True)
    grade = models.ForeignKey(SchoolGrade, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    teacher_comment = models.CharField(_("Комментарий учителя"), max_length=500, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("homework", "student")]


class TimetableEntry(_OwnedRecord):
    class Weekday(models.IntegerChoices):
        MON = 0, _("Понедельник")
        TUE = 1, _("Вторник")
        WED = 2, _("Среда")
        THU = 3, _("Четверг")
        FRI = 4, _("Пятница")
        SAT = 5, _("Суббота")

    school_class = models.ForeignKey(SchoolClass, null=True, blank=True, on_delete=models.CASCADE, related_name="timetable")
    subject = models.ForeignKey(SchoolSubject, on_delete=models.CASCADE, related_name="timetable")
    teacher = models.ForeignKey(SchoolTeacher, null=True, blank=True, on_delete=models.SET_NULL, related_name="timetable")
    weekday = models.PositiveSmallIntegerField(_("День"), choices=Weekday.choices)
    lesson_number = models.PositiveSmallIntegerField(_("Урок №"), validators=[MinValueValidator(1), MaxValueValidator(12)])
    start_time = models.TimeField(_("Начало"))
    end_time = models.TimeField(_("Конец"))
    room = models.CharField(_("Кабинет"), max_length=20, blank=True)

    class Meta:
        ordering = ["weekday", "lesson_number"]
        indexes = [models.Index(fields=["school_class", "weekday"])]

    def __str__(self):
        return f"{self.get_weekday_display()} {self.lesson_number}. {self.subject}"


class TimetableChange(_OwnedRecord):
    class Kind(models.TextChoices):
        CANCELLED = "cancelled", _("Отменён")
        REPLACED = "replaced", _("Замена")
        MOVED = "moved", _("Перенос / другой кабинет")

    entry = models.ForeignKey(TimetableEntry, on_delete=models.CASCADE, related_name="changes")
    date = models.DateField(_("Дата"))
    kind = models.CharField(max_length=16, choices=Kind.choices)
    new_subject = models.ForeignKey(SchoolSubject, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    new_teacher = models.ForeignKey(SchoolTeacher, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    new_room = models.CharField(max_length=20, blank=True)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["date"]
        unique_together = [("entry", "date")]


class SchoolAttendance(_OwnedRecord):
    class Status(models.TextChoices):
        PRESENT = "present", _("Присутствовал")
        ABSENT = "absent", _("Отсутствовал")
        EXCUSED = "excused", _("Уважительная причина")
        LATE = "late", _("Опоздание")

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="school_attendance")
    date = models.DateField(_("Дата"))
    subject = models.ForeignKey(SchoolSubject, null=True, blank=True, on_delete=models.SET_NULL, related_name="attendance")
    lesson_number = models.PositiveSmallIntegerField(null=True, blank=True)
    status = models.CharField(_("Статус"), max_length=16, choices=Status.choices)
    minutes_late = models.PositiveSmallIntegerField(default=0)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-date", "lesson_number"]
        indexes = [models.Index(fields=["student", "date"])]


class SchoolExam(_OwnedRecord):
    school_class = models.ForeignKey(SchoolClass, null=True, blank=True, on_delete=models.CASCADE, related_name="exams")
    subject = models.ForeignKey(SchoolSubject, on_delete=models.CASCADE, related_name="exams")
    title = models.CharField(_("Название"), max_length=200)
    date = models.DateField(_("Дата"))
    start_time = models.TimeField(null=True, blank=True)
    room = models.CharField(max_length=20, blank=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["date"]


class SchoolAnnouncement(models.Model):
    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="announcements")
    school_class = models.ForeignKey(SchoolClass, null=True, blank=True, on_delete=models.CASCADE, related_name="announcements")
    title = models.CharField(_("Заголовок"), max_length=200)
    body = models.TextField(_("Текст"))
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    source = models.CharField(max_length=16, choices=Source.choices, default=Source.SCHOOL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


# ---------------- Smart School Library ----------------
def textbook_cover_to(instance, filename):
    return f"public/textbooks/{uuid.uuid4().hex}{filename[filename.rfind('.'):]}"


def textbook_pdf_to(instance, filename):
    return f"private/textbooks/{uuid.uuid4().hex}.pdf"


class SchoolTextbook(models.Model):
    class Verification(models.TextChoices):
        VERIFIED = "verified", _("Проверен")
        UNVERIFIED = "unverified", _("Не проверен")
        REJECTED = "rejected", _("Отклонён")

    title = models.CharField(_("Название"), max_length=255)
    subject_code = models.SlugField(_("Код предмета"), max_length=60, help_text=_("Совпадает с кодом предмета школы, напр. algebra"))
    subject_name = models.CharField(_("Предмет"), max_length=120)
    grade = models.PositiveSmallIntegerField(_("Класс"), validators=[MinValueValidator(1), MaxValueValidator(12)])
    language = models.CharField(_("Язык"), max_length=5, choices=InstructionLanguage.choices)
    curriculum = models.ForeignKey(Curriculum, null=True, blank=True, on_delete=models.SET_NULL, related_name="textbooks")
    authors = models.CharField(_("Авторы"), max_length=255, blank=True)
    publisher = models.CharField(_("Издательство"), max_length=200, blank=True)
    year = models.PositiveSmallIntegerField(_("Год издания"), null=True, blank=True)
    academic_year = models.CharField(_("Учебный год"), max_length=9, blank=True)
    cover = models.ImageField(_("Обложка"), upload_to=textbook_cover_to, blank=True, validators=[validate_image_file])
    pdf = models.FileField(_("PDF (если есть право распространения)"), upload_to=textbook_pdf_to, blank=True, validators=[validate_document_file])
    source_name = models.CharField(_("Источник"), max_length=200, help_text=_("Напр. «Министерство образования и науки РТ, maorif.tj»"))
    source_url = models.URLField(_("Ссылка на источник"), blank=True)
    license = models.CharField(_("Лицензия / основание размещения"), max_length=200, blank=True)
    verification = models.CharField(_("Проверка"), max_length=16, choices=Verification.choices, default=Verification.UNVERIFIED, db_index=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    verified_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["grade", "subject_name", "title"]
        indexes = [models.Index(fields=["grade", "language", "subject_code"])]

    def __str__(self):
        return f"{self.title} ({self.grade} кл.)"

    def get_absolute_url(self):
        return reverse("school:textbook", args=[self.pk])


class ClassTextbook(models.Model):
    """Evidence that a textbook is used by a specific class (confirmed by the school or an administrator)."""

    school_class = models.ForeignKey(SchoolClass, on_delete=models.CASCADE, related_name="textbooks")
    subject = models.ForeignKey(SchoolSubject, on_delete=models.CASCADE, related_name="class_textbooks")
    textbook = models.ForeignKey(SchoolTextbook, on_delete=models.CASCADE, related_name="class_links")
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    evidence = models.CharField(_("Основание"), max_length=255, help_text=_("Напр. «список учебников школы на 2026-2027»"))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("school_class", "subject", "textbook")]


# ---------------- eDonish integration ----------------
class SchoolIntegration(models.Model):
    class Provider(models.TextChoices):
        EDONISH = "edonish", "eDonish"

    class Status(models.TextChoices):
        NOT_CONNECTED = "not_connected", _("Не подключено")
        CONNECTED = "connected", _("Подключено")
        FILE_IMPORT = "file_import", _("Импорт из файла")
        ERROR = "error", _("Ошибка")
        EXPIRED = "expired", _("Авторизация истекла")
        DISCONNECTED = "disconnected", _("Отключено")

    class Mode(models.TextChoices):
        OFFICIAL_API = "official_api", _("Официальный API")
        FILE_IMPORT = "file_import", _("Импорт файлов")
        MANUAL = "manual", _("Ручной ввод")

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="school_integrations")
    provider = models.CharField(max_length=20, choices=Provider.choices, default=Provider.EDONISH)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NOT_CONNECTED)
    mode = models.CharField(max_length=20, choices=Mode.choices, default=Mode.FILE_IMPORT)
    external_student_id = models.CharField(max_length=80, blank=True)
    external_school_name = models.CharField(max_length=200, blank=True)
    external_class_name = models.CharField(max_length=40, blank=True)
    # Encrypted (Fernet) tokens for an official OAuth-style connection. Passwords are never stored.
    access_token_enc = models.BinaryField(null=True, blank=True, editable=False)
    refresh_token_enc = models.BinaryField(null=True, blank=True, editable=False)
    token_expires_at = models.DateTimeField(null=True, blank=True)
    consent_at = models.DateTimeField(null=True, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("user", "provider")]

    def __str__(self):
        return f"{self.user} · {self.provider} · {self.status}"


class SchoolSyncHistory(models.Model):
    class Status(models.TextChoices):
        RUNNING = "running", _("Выполняется")
        SUCCESS = "success", _("Успешно")
        PARTIAL = "partial", _("Частично")
        FAILED = "failed", _("Ошибка")

    integration = models.ForeignKey(SchoolIntegration, null=True, blank=True, on_delete=models.CASCADE, related_name="history")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="school_imports")
    mode = models.CharField(max_length=20, choices=SchoolIntegration.Mode.choices)
    dataset = models.CharField(max_length=30, blank=True)
    file_name = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RUNNING)
    created = models.PositiveIntegerField(default=0)
    updated = models.PositiveIntegerField(default=0)
    skipped = models.PositiveIntegerField(default=0)
    errors = models.JSONField(default=list, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]
