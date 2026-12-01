"""Speech-to-text through the OpenAI audio transcription API (optional, off by default).

Enabled only when STT_ENABLED=True and OPENAI_API_KEY is set — it reuses the same server-side OpenAI key,
so no extra secret is required.
"""
import openai
from django.conf import settings


class STTUnavailable(Exception):
    pass


class STTError(Exception):
    pass


def is_configured():
    return bool(settings.STT_ENABLED and settings.OPENAI_API_KEY)


def transcribe(file_obj, filename, language=None):
    if not is_configured():
        raise STTUnavailable("STT is disabled (STT_ENABLED=False or no OPENAI_API_KEY)")
    from .llm import _client

    kwargs = {"model": settings.OPENAI_STT_MODEL, "file": (filename, file_obj), "response_format": "verbose_json",
              "timestamp_granularities": ["segment"]}
    if language:
        kwargs["language"] = language
    try:
        result = _client().audio.transcriptions.create(**kwargs)
    except openai.APIConnectionError as exc:
        raise STTError("Сервис распознавания речи недоступен.") from exc
    except openai.APIStatusError as exc:
        raise STTError(f"Ошибка распознавания речи: HTTP {exc.status_code}") from exc
    payload = result.model_dump() if hasattr(result, "model_dump") else dict(result)
    segments = payload.get("segments") or []
    cues = [{"start": round(float(s["start"]), 3), "end": round(float(s["end"]), 3), "text": s["text"].strip()}
            for s in segments if (s.get("text") or "").strip()]
    if not cues and payload.get("text"):
        cues = [{"start": 0.0, "end": float(payload.get("duration") or 5), "text": payload["text"].strip()}]
    return cues, normalize_language(payload.get("language") or language or "")


NAMES = {"english": "en", "russian": "ru", "tajik": "tg", "german": "de", "french": "fr", "spanish": "es", "uzbek": "uz",
         "turkish": "tr", "chinese": "zh", "arabic": "ar", "japanese": "ja", "korean": "ko", "italian": "it", "portuguese": "pt",
         "ukrainian": "uk", "kazakh": "kk", "persian": "fa", "hindi": "hi"}


def normalize_language(value):
    value = (value or "").strip().lower()
    return NAMES.get(value, value[:16])
