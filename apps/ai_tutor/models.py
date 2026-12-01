import uuid

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from apps.core.validators import validate_media_file


class AIConversation(models.Model):
    class Mode(models.TextChoices):
        CHAT = "chat", _("Свободный диалог")
        EXPLAIN = "explain", _("Объяснить тему")
        STEP_BY_STEP = "steps", _("Пошаговое решение")
        PRACTICE = "practice", _("Практические задания")
        CHECK = "check", _("Проверить мой ответ")
        EXAM_PREP = "exam", _("Подготовка к экзамену")
        SUMMARY = "summary", _("Краткий конспект")
        QUIZ = "quiz", _("Создать тест")
        VIDEOS = "videos", _("Подобрать видео")
        RECOMMEND = "recommend", _("Что изучать дальше")

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_conversations")
    title = models.CharField(max_length=200, default="New conversation")
    course = models.ForeignKey("courses.Course", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    lesson = models.ForeignKey("courses.Lesson", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    mode = models.CharField(max_length=16, choices=Mode.choices, default=Mode.CHAT)
    language = models.CharField(max_length=5, default="ru")
    # Two strictly separated contexts: LEARNING (course/lesson/book) or SCHOOL (subject/homework/textbook)
    context = models.CharField(max_length=10, choices=[("learning", "LEARNING"), ("school", "SCHOOL")], default="learning")
    book = models.ForeignKey("library.DigitalBook", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    school_subject = models.ForeignKey("school.SchoolSubject", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    school_homework = models.ForeignKey("school.SchoolHomework", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    school_textbook = models.ForeignKey("school.SchoolTextbook", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("ai_tutor:teacher_conversation", args=[self.pk])


class AIMessage(models.Model):
    class Role(models.TextChoices):
        USER = "user", "user"
        ASSISTANT = "assistant", "assistant"

    conversation = models.ForeignKey(AIConversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=16, choices=Role.choices)
    content = models.TextField()
    mode = models.CharField(max_length=16, blank=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    data = models.JSONField(default=dict, blank=True)  # e.g. structured quiz or video results
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]


def ai_attachment_to(instance, filename):
    return f"private/ai/{instance.message.conversation.user_id}/{uuid.uuid4().hex}/{filename}"


class AIAttachment(models.Model):
    message = models.ForeignKey(AIMessage, on_delete=models.CASCADE, related_name="attachments")
    file = models.FileField(upload_to=ai_attachment_to)
    name = models.CharField(max_length=255)
    mime = models.CharField(max_length=80)
    size = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)


class AIRecommendation(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_recommendations")
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class VideoResource(models.Model):
    youtube_id = models.CharField(max_length=20, unique=True)
    title = models.CharField(max_length=300)
    channel_title = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    duration_seconds = models.PositiveIntegerField(default=0)
    thumbnail_url = models.URLField(blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    default_audio_language = models.CharField(max_length=16, blank=True)
    caption_languages = models.JSONField(default=list, blank=True)  # [{"id","language","name","kind"}]
    captions_checked_at = models.DateTimeField(null=True, blank=True)
    fetched_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("ai_tutor:video", args=[self.youtube_id])

    @property
    def duration_display(self):
        s = self.duration_seconds
        h, rem = divmod(s, 3600)
        m, sec = divmod(rem, 60)
        return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def stt_upload_to(instance, filename):
    return f"private/stt/{uuid.uuid4().hex}/{filename}"


class SubtitleTrack(models.Model):
    class Source(models.TextChoices):
        YOUTUBE = "youtube", _("YouTube (официальный API)")
        UPLOAD = "upload", _("Загружен преподавателем")
        STT = "stt", _("Распознавание речи")
        TRANSLATION = "translation", _("AI-перевод")

    class Status(models.TextChoices):
        PENDING = "pending", _("В очереди")
        PROCESSING = "processing", _("Обрабатывается")
        READY = "ready", _("Готово")
        FAILED = "failed", _("Ошибка")

    video = models.ForeignKey(VideoResource, on_delete=models.CASCADE, related_name="subtitle_tracks")
    language = models.CharField(max_length=16)
    label = models.CharField(max_length=100, blank=True)
    source = models.CharField(max_length=16, choices=Source.choices)
    translated_from = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="translations")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    progress = models.PositiveSmallIntegerField(default=0)
    error = models.TextField(blank=True)
    cues = models.JSONField(default=list, blank=True)  # [{"start": float, "end": float, "text": str}]
    media_file = models.FileField(upload_to=stt_upload_to, blank=True, validators=[validate_media_file])
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["language", "-created_at"]

    def __str__(self):
        return f"{self.video.youtube_id} [{self.language}/{self.source}]"


class VideoWatchHistory(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="video_history")
    video = models.ForeignKey(VideoResource, on_delete=models.CASCADE, related_name="watch_history")
    search_query = models.CharField(max_length=200, blank=True)
    last_position = models.PositiveIntegerField(default=0)
    watched_seconds = models.PositiveIntegerField(default=0)
    first_watched_at = models.DateTimeField(auto_now_add=True)
    last_watched_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("user", "video")]
        ordering = ["-last_watched_at"]


class VideoSearch(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="video_searches")
    query = models.CharField(max_length=200)
    results = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
