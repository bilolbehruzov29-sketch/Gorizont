"""Personal reading state shared by the LEARNING Digital Library and the SCHOOL textbook library.

Each row points to exactly one document: a DigitalBook (LEARNING) or a SchoolTextbook (SCHOOL),
enforced by a check constraint — the two libraries stay separate.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q

ONE_DOC = Q(book__isnull=False, textbook__isnull=True) | Q(book__isnull=True, textbook__isnull=False)


class _DocRef(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    book = models.ForeignKey("library.DigitalBook", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    textbook = models.ForeignKey("school.SchoolTextbook", null=True, blank=True, on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class ReadingProgress(_DocRef):
    last_page = models.PositiveIntegerField(default=1)
    total_pages = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=ONE_DOC, name="progress_one_doc"),
            models.UniqueConstraint(fields=["user", "book"], condition=Q(book__isnull=False), name="progress_user_book"),
            models.UniqueConstraint(fields=["user", "textbook"], condition=Q(textbook__isnull=False), name="progress_user_textbook"),
        ]

    @property
    def percent(self):
        return round(self.last_page * 100 / self.total_pages) if self.total_pages else 0


class Bookmark(_DocRef):
    page = models.PositiveIntegerField()
    label = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["page"]
        constraints = [models.CheckConstraint(condition=ONE_DOC, name="bookmark_one_doc")]


class Note(_DocRef):
    page = models.PositiveIntegerField()
    text = models.TextField(max_length=5000)
    quote = models.CharField(max_length=500, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["page", "created_at"]
        constraints = [models.CheckConstraint(condition=ONE_DOC, name="note_one_doc")]


class Favorite(_DocRef):
    class Meta:
        constraints = [
            models.CheckConstraint(condition=ONE_DOC, name="favorite_one_doc"),
            models.UniqueConstraint(fields=["user", "book"], condition=Q(book__isnull=False), name="fav_user_book"),
            models.UniqueConstraint(fields=["user", "textbook"], condition=Q(textbook__isnull=False), name="fav_user_textbook"),
        ]
