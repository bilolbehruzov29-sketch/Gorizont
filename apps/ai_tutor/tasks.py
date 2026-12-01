import logging

from celery import shared_task

from . import stt, subtitles, youtube
from .llm import AIError, AIUnavailable
from .models import SubtitleTrack

logger = logging.getLogger(__name__)


def _fail(track, message):
    track.status, track.error = SubtitleTrack.Status.FAILED, str(message)[:2000]
    track.save(update_fields=["status", "error", "updated_at"])


def queue_translation(source, target="ru", user=None):
    """Create (or reuse) the translation track and schedule the work."""
    track, _ = SubtitleTrack.objects.update_or_create(
        video=source.video, language=target, source=SubtitleTrack.Source.TRANSLATION, translated_from=source,
        defaults={"status": SubtitleTrack.Status.PENDING, "progress": 0, "error": "", "created_by": user,
                  "label": f"{target.upper()} · AI ← {source.language.upper()}"})
    translate_track.delay(track.pk)
    return track


@shared_task
def translate_track(track_id):
    track = SubtitleTrack.objects.select_related("translated_from", "video").get(pk=track_id)
    src = track.translated_from
    if not src or src.status != SubtitleTrack.Status.READY:
        return _fail(track, "Исходные субтитры не готовы.")
    track.status = SubtitleTrack.Status.PROCESSING
    track.save(update_fields=["status", "updated_at"])

    def progress(p):
        SubtitleTrack.objects.filter(pk=track.pk).update(progress=p)

    try:
        cues, missing = subtitles.translate_cues(src.cues, src.language, track.language, progress=progress)
    except (AIError, AIUnavailable) as exc:
        return _fail(track, exc)
    except Exception as exc:  # noqa: BLE001
        logger.exception("translation failed")
        return _fail(track, f"Ошибка перевода: {exc}")
    track.cues, track.status, track.progress = cues, SubtitleTrack.Status.READY, 100
    track.error = f"Не переведено реплик: {missing}" if missing else ""
    track.save()
    return len(cues)


@shared_task
def fetch_youtube_caption(track_id, caption_id, auto_translate=True):
    track = SubtitleTrack.objects.select_related("video").get(pk=track_id)
    track.status = SubtitleTrack.Status.PROCESSING
    track.save(update_fields=["status", "updated_at"])
    try:
        cues = subtitles.parse_subtitles(youtube.download_caption(caption_id))
    except (youtube.YouTubeError, youtube.YouTubeUnavailable) as exc:
        return _fail(track, exc)
    if not cues:
        return _fail(track, "Дорожка субтитров пуста.")
    track.cues, track.status, track.progress = cues, SubtitleTrack.Status.READY, 100
    track.save()
    if auto_translate and not track.language.startswith("ru"):
        queue_translation(track, "ru", track.created_by)
    return len(cues)


@shared_task
def transcribe_track(track_id, auto_translate=True):
    track = SubtitleTrack.objects.get(pk=track_id)
    track.status = SubtitleTrack.Status.PROCESSING
    track.save(update_fields=["status", "updated_at"])
    try:
        with track.media_file.open("rb") as fh:
            cues, lang = stt.transcribe(fh, track.media_file.name.rsplit("/", 1)[-1], track.language or None)
    except (stt.STTError, stt.STTUnavailable) as exc:
        return _fail(track, exc)
    if not cues:
        return _fail(track, "Речь не распознана.")
    track.cues, track.status, track.progress = cues, SubtitleTrack.Status.READY, 100
    if lang and not track.language:
        track.language = lang[:16]
    track.save()
    track.media_file.delete(save=False)  # audio is no longer needed
    if auto_translate and not (track.language or "").startswith("ru"):
        queue_translation(track, "ru", track.created_by)
    return len(cues)
