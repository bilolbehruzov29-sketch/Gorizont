import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from apps.core.validators import validate_document_file, validate_image_file


def library_upload_to(instance, filename):
    return f"private/library/{uuid.uuid4().hex}/{filename}"


class LibraryItem(models.Model):
    class Visibility(models.TextChoices):
        PLATFORM = "platform", _("Все пользователи платформы")
        COURSE = "course", _("Только участники курса")

    title = models.CharField(_("Название"), max_length=200)
    description = models.TextField(_("Описание"), blank=True)
    file = models.FileField(_("Файл"), upload_to=library_upload_to, validators=[validate_document_file])
    category = models.ForeignKey("courses.CourseCategory", null=True, blank=True, on_delete=models.SET_NULL, verbose_name=_("Категория"))
    course = models.ForeignKey("courses.Course", null=True, blank=True, on_delete=models.CASCADE, related_name="library_items", verbose_name=_("Курс"))
    visibility = models.CharField(_("Доступ"), max_length=16, choices=Visibility.choices, default=Visibility.PLATFORM)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="library_items")
    downloads = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    @property
    def extension(self):
        name = self.file.name or ""
        return name.rsplit(".", 1)[-1].lower() if "." in name else ""

    def can_view(self, user):
        if not user.is_authenticated:
            return False
        if self.visibility == self.Visibility.PLATFORM or user.is_platform_admin or self.uploaded_by_id == user.id:
            return True
        return bool(self.course and self.course.can_view_content(user))


def visible_library_items(user):
    qs = LibraryItem.objects.select_related("course", "category", "uploaded_by")
    if user.is_platform_admin:
        return qs
    return qs.filter(
        Q(visibility=LibraryItem.Visibility.PLATFORM)
        | Q(uploaded_by=user)
        | Q(course__enrollments__student=user, course__enrollments__status__in=("approved", "completed"))
        | Q(course__teacher=user)
    ).distinct()


# ---------------- LEARNING: Digital Library (independent of school textbooks) ----------------
def book_cover_to(instance, filename):
    return f"public/books/{uuid.uuid4().hex}{filename[filename.rfind('.'):]}"


def book_pdf_to(instance, filename):
    return f"private/books/{uuid.uuid4().hex}.pdf"


class BookCategory(models.Model):
    name = models.CharField(_("Название"), max_length=80, unique=True)
    slug = models.SlugField(unique=True)
    icon = models.CharField(max_length=40, default="bi-book")
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]
        verbose_name_plural = "Book categories"

    def __str__(self):
        return self.name


class DigitalBook(models.Model):
    class License(models.TextChoices):
        PUBLIC_DOMAIN = "public_domain", _("Общественное достояние")
        CC_BY = "cc_by", "Creative Commons BY"
        CC_BY_SA = "cc_by_sa", "Creative Commons BY-SA"
        CC_BY_NC = "cc_by_nc", "Creative Commons BY-NC"
        PERMISSION = "permission", _("С разрешения правообладателя")
        OWN = "own", _("Собственный материал «Горизонт»")

    title = models.CharField(_("Название"), max_length=255)
    author = models.CharField(_("Автор"), max_length=255)
    description = models.TextField(_("Описание"), blank=True)
    category = models.ForeignKey(BookCategory, on_delete=models.PROTECT, related_name="books", verbose_name=_("Категория"))
    language = models.CharField(_("Язык"), max_length=5, default="ru")
    level = models.CharField(_("Уровень"), max_length=20, blank=True)
    publisher = models.CharField(_("Издательство"), max_length=200, blank=True)
    year = models.PositiveSmallIntegerField(_("Год"), null=True, blank=True)
    pages = models.PositiveIntegerField(_("Страниц"), default=0)
    cover = models.ImageField(_("Обложка"), upload_to=book_cover_to, blank=True, validators=[validate_image_file])
    pdf = models.FileField(_("PDF"), upload_to=book_pdf_to, validators=[validate_document_file])
    license = models.CharField(_("Лицензия"), max_length=20, choices=License.choices)
    source_url = models.URLField(_("Источник"), blank=True)
    is_published = models.BooleanField(_("Опубликована"), default=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["title"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        from django.urls import reverse

        return reverse("library:book", args=[self.pk])
