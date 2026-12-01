import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from datetime import timedelta

from django.http import FileResponse, HttpResponse, JsonResponse
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core.permissions import has_role
from apps.core.validators import validate_media_file, validate_subtitle_file
from apps.courses.models import Course, Lesson

from . import llm, services, subtitles, tasks, youtube
from .models import AIConversation, AIMessage, SubtitleTrack, VideoResource, VideoSearch, VideoWatchHistory


def _json_error(message, status=400):
    return JsonResponse({"error": message}, status=status)


def _available_courses(user):
    if user.is_platform_admin:
        return Course.objects.all()
    if user.is_teacher:
        return Course.objects.filter(Q(teacher=user) | Q(assistants=user)).distinct()
    return Course.objects.filter(enrollments__student=user, enrollments__status__in=("approved", "completed"))


def _message_dict(m):
    return {"id": m.pk, "role": m.role, "content": m.content, "mode": m.mode, "data": m.data,
            "created": m.created_at.strftime("%H:%M"),
            "attachments": [{"id": a.pk, "name": a.name, "mime": a.mime, "url": f"/ai/teacher/attachments/{a.pk}/"} for a in m.attachments.all()]}


# ---------------- AI Teacher ----------------
def _school_options(user):
    """Subjects, open homework and textbooks the user may use as SCHOOL context."""
    from apps.school import services as SS
    from apps.school.models import SchoolSubject

    if user.is_student:
        profile = SS.profile_for(user)
        if not profile or not profile.is_complete:
            return None
        hw = SS.student_homework(user, profile).filter(due_date__gte=timezone.localdate() - timedelta(days=14)).select_related("subject")[:40]
        tbs = [t for _s, items in SS.match_textbooks(profile) for t, _r, _e in items]
        return {"subjects": list(SS.student_subjects(user, profile)), "homework": list(hw), "textbooks": tbs}
    if user.school_teacher:
        subs = SchoolSubject.objects.filter(class_subjects__teacher=user.school_teacher).distinct()
        return {"subjects": list(subs), "homework": [], "textbooks": []}
    return None


def _resolve_context(user, data):
    """Validate requested context objects against the user's permissions. Returns kwargs for AIConversation."""
    from apps.library.models import DigitalBook

    ctx = data.get("context") if data.get("context") in ("school", "learning") else "learning"
    out = {"context": ctx}
    if ctx == "school":
        opts = _school_options(user)
        if opts is None:
            raise PermissionDenied
        def pick(items, key):
            raw = data.get(key)
            if not raw:
                return None
            found = next((o for o in items if str(o.pk) == str(raw)), None)
            if found is None:
                raise PermissionDenied
            return found
        hw = pick(opts["homework"], "homework")
        out.update(school_homework=hw, school_subject=hw.subject if hw else pick(opts["subjects"], "subject"), school_textbook=pick(opts["textbooks"], "textbook"))
        return out
    course = get_object_or_404(Course, pk=data["course"]) if data.get("course") else None
    lesson = get_object_or_404(Lesson, pk=data["lesson"]) if data.get("lesson") else None
    services.validate_context(user, course, lesson)
    book = None
    if data.get("book"):
        book = get_object_or_404(DigitalBook, pk=data["book"], is_published=True)
    out.update(course=course or (lesson.course if lesson else None), lesson=lesson, book=book)
    return out


@login_required
def teacher(request, pk=None):
    from apps.library.models import DigitalBook

    user = request.user
    conv = get_object_or_404(AIConversation, pk=pk, user=user) if pk else None
    courses = _available_courses(user)
    course = conv.course if conv else courses.filter(pk=request.GET.get("course")).first() if request.GET.get("course") else None
    lesson = conv.lesson if conv else None
    if not conv and request.GET.get("lesson") and course:
        lesson = course.lessons.filter(pk=request.GET["lesson"]).first()
    school = _school_options(user)
    context = conv.context if conv else ("school" if request.GET.get("context") == "school" and school else "learning")
    initial = {k: request.GET.get(k, "") for k in ("subject", "homework", "textbook", "book")}
    if request.GET.get("textbook") and school:
        context = "school"
    return render(request, "ai_tutor/teacher.html", {
        "conv": conv, "conversations": user.ai_conversations.all()[:40], "courses": courses,
        "course": course, "lesson": lesson, "modes": AIConversation.Mode.choices, "prefill": request.GET.get("q", ""),
        "history": [_message_dict(m) for m in conv.messages.prefetch_related("attachments")] if conv else [],
        "manageable_courses": [c for c in courses if c.can_manage(user)] if has_role(user, "teacher", "admin") else [],
        "lessons_map": {c.pk: [[lsn.pk, lsn.title] for lsn in (c.lessons.all() if c.can_manage(user) else c.lessons.filter(is_published=True))]
                        for c in courses},
        "school": school, "context": context, "initial": initial, "books": DigitalBook.objects.filter(is_published=True).only("pk", "title")[:200],
    })


@login_required
@require_POST
def teacher_send(request):
    if not llm.is_configured():
        return _json_error(_("AI не подключён: администратор должен указать ANTHROPIC_API_KEY в .env."), 503)
    if request.content_type and request.content_type.startswith("multipart/"):
        data, files = request.POST.dict(), request.FILES.getlist("files")
    else:
        try:
            data, files = json.loads(request.body), []
        except ValueError:
            return _json_error("bad json")
    user = request.user
    conv = None
    if data.get("conversation"):
        conv = get_object_or_404(AIConversation, pk=data["conversation"], user=user)
    else:
        try:
            ctx = _resolve_context(user, data)
        except PermissionDenied:
            return _json_error(_("Нет доступа к выбранному контексту."), 403)
        language = data.get("language") if data.get("language") in ("ru", "en", "tg") else user.preferred_language
        conv = AIConversation.objects.create(user=user, language=language, **ctx)
    if data.get("language") in ("ru", "en", "tg") and data["language"] != conv.language:
        conv.language = data["language"]
        conv.save(update_fields=["language"])
    try:
        reply = services.send_message(conv, data.get("message", ""), data.get("mode", "chat"), files)
    except ValidationError as exc:
        if not conv.messages.exists():
            conv.delete()
        return _json_error(" ".join(exc.messages), 400 if files else 429)
    except llm.AIError as exc:
        if not conv.messages.exists():
            conv.delete()
        return _json_error(str(exc), 502)
    user_msg = conv.messages.filter(role="user").order_by("-id").first()
    return JsonResponse({"conversation": conv.pk, "title": conv.title, "message": _message_dict(reply),
                         "user_message": _message_dict(user_msg) if user_msg else None})


@login_required
def attachment_file(request, pk):
    from .models import AIAttachment

    a = get_object_or_404(AIAttachment, pk=pk, message__conversation__user=request.user)  # owner only
    return FileResponse(a.file.open("rb"), as_attachment=not a.mime.startswith("image/"), filename=a.name)


@login_required
@require_POST
def conversation_delete(request, pk):
    get_object_or_404(AIConversation, pk=pk, user=request.user).delete()
    return redirect("ai_tutor:teacher")


@login_required
@require_POST
def quiz_to_exam(request, pk):
    msg = get_object_or_404(AIMessage, pk=pk, conversation__user=request.user)
    course = get_object_or_404(Course, pk=request.POST.get("course"))
    try:
        exam = services.quiz_to_exam(msg, course, request.user)
    except (PermissionDenied, ValidationError) as exc:
        messages.error(request, str(exc) or _("Недостаточно прав."))
        return redirect(msg.conversation)
    messages.success(request, _("Черновик теста создан. Проверьте вопросы и опубликуйте."))
    return redirect("assessments:exam_questions", exam.pk)


@login_required
@require_POST
def recommendations(request):
    if not request.user.is_student:
        raise PermissionDenied
    try:
        services.generate_recommendations(request.user)
        messages.success(request, _("Рекомендации обновлены."))
    except (llm.AIError, llm.AIUnavailable, ValidationError) as exc:
        messages.error(request, " ".join(getattr(exc, "messages", [str(exc)])))
    return redirect("core:dashboard")


# ---------------- AI Video Tutor ----------------
@login_required
def videos(request):
    q = request.GET.get("q", "").strip()
    results, error = [], None
    if q:
        try:
            results = youtube.search(q, language=request.GET.get("lang", "ru"))
            VideoSearch.objects.create(user=request.user, query=q[:200], results=[v.youtube_id for v in results])
        except youtube.YouTubeUnavailable:
            error = "not_configured"
        except youtube.YouTubeError as exc:
            error = str(exc)
    return render(request, "ai_tutor/videos.html", {
        "q": q, "results": results, "error": error, "lang": request.GET.get("lang", "ru"),
        "history": request.user.video_history.select_related("video")[:12],
        "recent_searches": request.user.video_searches.values_list("query", flat=True)[:8],
    })


@login_required
def video(request, youtube_id):
    vid = youtube.extract_video_id(youtube_id)
    if not vid:
        raise PermissionDenied
    video = VideoResource.objects.filter(youtube_id=vid).first()
    error = None
    if youtube.is_configured() and (video is None or not video.captions_checked_at):
        try:
            video = youtube.get_video(vid)
            youtube.list_captions(video)
        except youtube.YouTubeError as exc:
            error = str(exc)
    if video is None:
        video = VideoResource.objects.create(youtube_id=vid, title=f"YouTube {vid}")
    history, _c = VideoWatchHistory.objects.get_or_create(user=request.user, video=video)
    from apps.gamification.services import evaluate_achievements

    evaluate_achievements(request.user, ["videos_watched"])
    lesson = Lesson.objects.filter(pk=request.GET.get("lesson")).first() if request.GET.get("lesson") else None
    return render(request, "ai_tutor/video.html", {
        "video": video, "error": error, "history": history, "lesson": lesson,
        "can_manage_subs": has_role(request.user, "teacher", "admin"),
        "yt_oauth": youtube.oauth_configured(), "stt": tasks.stt.is_configured(), "ai": llm.is_configured(),
        "lang_names": subtitles.LANG_NAMES,
    })


def _track_dict(t):
    return {"id": t.pk, "language": t.language, "label": t.label or t.language.upper(), "source": t.source,
            "source_label": t.get_source_display(), "status": t.status, "progress": t.progress, "error": t.error,
            "count": len(t.cues), "from": t.translated_from_id}


@login_required
def video_tracks(request, youtube_id):
    video = get_object_or_404(VideoResource, youtube_id=youtube_id)
    return JsonResponse({"tracks": [_track_dict(t) for t in video.subtitle_tracks.all()], "captions": video.caption_languages})


@login_required
def track_cues(request, youtube_id, pk):
    t = get_object_or_404(SubtitleTrack, pk=pk, video__youtube_id=youtube_id, status="ready")
    if request.GET.get("format") == "vtt":
        resp = HttpResponse(subtitles.to_vtt(t.cues), content_type="text/vtt; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="{youtube_id}.{t.language}.vtt"'
        return resp
    return JsonResponse({"track": _track_dict(t), "cues": t.cues})


@login_required
@require_POST
def translate(request, youtube_id):
    if not llm.is_configured():
        return _json_error(_("AI-перевод недоступен: не задан ANTHROPIC_API_KEY."), 503)
    data = json.loads(request.body or "{}")
    src = get_object_or_404(SubtitleTrack, pk=data.get("track"), video__youtube_id=youtube_id, status="ready")
    target = data.get("target", "ru") if data.get("target") in ("ru", "en", "tg") else "ru"
    existing = SubtitleTrack.objects.filter(translated_from=src, language=target, status__in=("ready", "processing", "pending")).first()
    track = existing or tasks.queue_translation(src, target, request.user)
    return JsonResponse({"track": _track_dict(track)})


def _require_sub_manager(request):
    if not has_role(request.user, "teacher", "admin"):
        raise PermissionDenied


@login_required
@require_POST
def fetch_captions(request, youtube_id):
    _require_sub_manager(request)
    if not youtube.oauth_configured():
        return _json_error(_("Загрузка дорожек через captions.download требует OAuth владельца канала (YOUTUBE_OAUTH_*)."), 503)
    video = get_object_or_404(VideoResource, youtube_id=youtube_id)
    data = json.loads(request.body or "{}")
    cap = next((c for c in video.caption_languages if c["id"] == data.get("caption")), None)
    if not cap:
        return _json_error("caption not found", 404)
    track, _c = SubtitleTrack.objects.update_or_create(
        video=video, language=cap["language"], source=SubtitleTrack.Source.YOUTUBE,
        defaults={"status": "pending", "error": "", "label": f"{cap['language'].upper()} · YouTube{' (auto)' if cap.get('auto') else ''}", "created_by": request.user})
    tasks.fetch_youtube_caption.delay(track.pk, cap["id"])
    return JsonResponse({"track": _track_dict(track)})


@login_required
@require_POST
def upload_subtitles(request, youtube_id):
    _require_sub_manager(request)
    video = get_object_or_404(VideoResource, youtube_id=youtube_id)
    f, language = request.FILES.get("file"), (request.POST.get("language") or "").strip()[:16]
    if not f or not language:
        return _json_error(_("Выберите файл .srt/.vtt и язык."))
    try:
        validate_subtitle_file(f)
    except ValidationError as exc:
        return _json_error(" ".join(exc.messages))
    cues = subtitles.parse_subtitles(f.read().decode("utf-8", errors="replace"))
    if not cues:
        return _json_error(_("Не удалось разобрать файл субтитров."))
    track = SubtitleTrack.objects.create(video=video, language=language, source=SubtitleTrack.Source.UPLOAD, status="ready",
                                         progress=100, cues=cues, created_by=request.user, label=f"{language.upper()} · {_('загружено')}")
    if not language.startswith("ru") and request.POST.get("auto_translate") == "1" and llm.is_configured():
        tasks.queue_translation(track, "ru", request.user)
    return JsonResponse({"track": _track_dict(track)})


@login_required
@require_POST
def speech_to_text(request, youtube_id):
    """STT on an audio/video file the teacher is allowed to use (e.g. own lecture recording)."""
    _require_sub_manager(request)
    if not tasks.stt.is_configured():
        return _json_error(_("Распознавание речи не настроено (STT_API_URL)."), 503)
    video = get_object_or_404(VideoResource, youtube_id=youtube_id)
    f = request.FILES.get("file")
    if not f or request.POST.get("rights") != "1":
        return _json_error(_("Загрузите аудио и подтвердите право на его использование."))
    try:
        validate_media_file(f)
    except ValidationError as exc:
        return _json_error(" ".join(exc.messages))
    track = SubtitleTrack.objects.create(video=video, language=(request.POST.get("language") or "")[:16], source=SubtitleTrack.Source.STT,
                                         status="pending", media_file=f, created_by=request.user, label=_("Распознано (STT)"))
    tasks.transcribe_track.delay(track.pk)
    return JsonResponse({"track": _track_dict(track)})


@login_required
@require_POST
def video_progress(request, youtube_id):
    data = json.loads(request.body or "{}")
    h = get_object_or_404(VideoWatchHistory, user=request.user, video__youtube_id=youtube_id)
    h.last_position = max(0, int(data.get("position", 0)))
    h.watched_seconds += max(0, min(int(data.get("delta", 0)), 120))
    h.save(update_fields=["last_position", "watched_seconds", "last_watched_at"])
    return JsonResponse({"ok": True})


@login_required
@require_POST
def video_explain(request, youtube_id):
    if not llm.is_configured():
        return _json_error(_("AI не подключён (ANTHROPIC_API_KEY)."), 503)
    video = get_object_or_404(VideoResource, youtube_id=youtube_id)
    data = json.loads(request.body or "{}")
    lang = data.get("language") if data.get("language") in ("ru", "en", "tg") else "ru"
    track = video.subtitle_tracks.filter(status="ready").order_by("-source").first()
    preferred = video.subtitle_tracks.filter(status="ready", language=lang).first() or track
    try:
        services.check_daily_limit(request.user)
        text = services.explain_video(video, lang, preferred.cues if preferred else None)
    except ValidationError as exc:
        return _json_error(" ".join(exc.messages), 429)
    except llm.AIError as exc:
        return _json_error(str(exc), 502)
    return JsonResponse({"text": text, "based_on": preferred.label if preferred else "description"})
