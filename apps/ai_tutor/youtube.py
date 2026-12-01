"""YouTube Data API v3 client (official endpoints only; no scraping, no media download)."""
import re
from datetime import datetime

import requests
from django.conf import settings
from django.utils import timezone

API = "https://www.googleapis.com/youtube/v3"
TOKEN_URL = "https://oauth2.googleapis.com/token"
_ID_RE = re.compile(r"(?:v=|/embed/|youtu\.be/|/shorts/|/live/)([A-Za-z0-9_-]{11})")


class YouTubeUnavailable(Exception):
    pass


class YouTubeError(Exception):
    pass


def is_configured():
    return bool(settings.YOUTUBE_API_KEY)


def oauth_configured():
    return bool(settings.YOUTUBE_OAUTH_CLIENT_ID and settings.YOUTUBE_OAUTH_CLIENT_SECRET and settings.YOUTUBE_OAUTH_REFRESH_TOKEN)


def extract_video_id(value):
    if not value:
        return None
    value = value.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", value):
        return value
    m = _ID_RE.search(value)
    return m.group(1) if m else None


def parse_duration(iso):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def _get(path, params, token=None):
    if not token and not is_configured():
        raise YouTubeUnavailable("YOUTUBE_API_KEY is not set")
    # The key travels in a header, never in the URL (keeps it out of proxy/server logs).
    headers = {"Authorization": f"Bearer {token}"} if token else {"X-Goog-Api-Key": settings.YOUTUBE_API_KEY}
    try:
        r = requests.get(f"{API}/{path}", params=params, headers=headers, timeout=20)
    except requests.RequestException as exc:
        raise YouTubeError("Нет соединения с YouTube API.") from exc
    if r.status_code == 403:
        reason = ""
        try:
            reason = r.json()["error"]["errors"][0].get("reason", "")
        except Exception:
            pass
        if reason in ("quotaExceeded", "dailyLimitExceeded"):
            raise YouTubeError("Исчерпана дневная квота YouTube Data API.")
        if reason == "forbidden" and path.startswith("captions/"):
            raise YouTubeError("YouTube не разрешает скачивать субтитры этого видео (доступно только владельцу канала или при включённых сторонних субтитрах).")
        raise YouTubeError(f"YouTube API отказал в доступе ({reason or 403}).")
    if r.status_code == 400:
        raise YouTubeError("Неверный запрос к YouTube API (проверьте ключ).")
    if r.status_code == 404:
        raise YouTubeError("Видео или дорожка субтитров не найдены.")
    if r.status_code >= 400:
        raise YouTubeError(f"Ошибка YouTube API: {r.status_code}")
    return r


def _upsert_videos(items):
    from .models import VideoResource

    out = []
    for it in items:
        sn, cd = it.get("snippet", {}), it.get("contentDetails", {})
        thumbs = sn.get("thumbnails", {})
        thumb = (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url", "")
        published = sn.get("publishedAt")
        v, _ = VideoResource.objects.update_or_create(
            youtube_id=it["id"],
            defaults={
                "title": sn.get("title", "")[:300], "channel_title": sn.get("channelTitle", "")[:200],
                "description": sn.get("description", ""), "duration_seconds": parse_duration(cd.get("duration")),
                "thumbnail_url": thumb, "default_audio_language": sn.get("defaultAudioLanguage", "") or sn.get("defaultLanguage", ""),
                "published_at": datetime.fromisoformat(published.replace("Z", "+00:00")) if published else None,
            },
        )
        out.append(v)
    return out


def search(query, language="ru", max_results=12):
    params = {"part": "snippet", "type": "video", "q": query, "maxResults": max_results, "videoEmbeddable": "true",
              "safeSearch": "strict", "relevanceLanguage": language, "order": "relevance"}
    ids = [it["id"]["videoId"] for it in _get("search", params).json().get("items", []) if it.get("id", {}).get("videoId")]
    if not ids:
        return []
    items = _get("videos", {"part": "snippet,contentDetails", "id": ",".join(ids)}).json().get("items", [])
    by_id = {v.youtube_id: v for v in _upsert_videos(items)}
    return [by_id[i] for i in ids if i in by_id]


def get_video(video_id):
    items = _get("videos", {"part": "snippet,contentDetails", "id": video_id}).json().get("items", [])
    if not items:
        raise YouTubeError("Видео не найдено или недоступно.")
    return _upsert_videos(items)[0]


def list_captions(video):
    """captions.list — works with an API key and tells which caption languages exist."""
    items = _get("captions", {"part": "snippet", "videoId": video.youtube_id}).json().get("items", [])
    langs = [{"id": it["id"], "language": it["snippet"].get("language", ""), "name": it["snippet"].get("name", ""),
              "kind": it["snippet"].get("trackKind", ""), "auto": it["snippet"].get("trackKind") == "asr"} for it in items]
    video.caption_languages = langs
    video.captions_checked_at = timezone.now()
    video.save(update_fields=["caption_languages", "captions_checked_at"])
    return langs


def _access_token():
    if not oauth_configured():
        raise YouTubeUnavailable("YouTube OAuth is not configured")
    try:
        r = requests.post(TOKEN_URL, data={
            "client_id": settings.YOUTUBE_OAUTH_CLIENT_ID, "client_secret": settings.YOUTUBE_OAUTH_CLIENT_SECRET,
            "refresh_token": settings.YOUTUBE_OAUTH_REFRESH_TOKEN, "grant_type": "refresh_token"}, timeout=20)
    except requests.RequestException as exc:
        raise YouTubeError("Нет соединения с Google OAuth.") from exc
    if r.status_code != 200:
        raise YouTubeError("Не удалось обновить OAuth-токен YouTube.")
    return r.json()["access_token"]


def download_caption(caption_id):
    """captions.download (official). Requires OAuth of an account allowed to access the track."""
    r = _get(f"captions/{caption_id}", {"tfmt": "vtt"}, token=_access_token())
    return r.content.decode("utf-8", errors="replace")
