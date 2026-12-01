from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Sum
from django.utils import timezone

from apps.core.models import PlatformSettings

from . import llm, prompts, youtube
from .models import AIConversation, AIMessage, AIRecommendation

HISTORY_LIMIT = 24
LESSON_CONTEXT_CHARS = 60000
DOC_CONTEXT_CHARS = 40000
ATTACH_IMAGE = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
ATTACH_TEXT = {".txt", ".md", ".csv", ".py", ".json"}
MAX_ATTACH_MB = 10


def pdf_excerpt(fieldfile, max_chars=DOC_CONTEXT_CHARS):
    """Text of a PDF (first pages up to max_chars), cached — used as AI context for books/textbooks."""
    from django.core.cache import cache

    if not fieldfile:
        return ""
    key = f"pdftext:{fieldfile.name}:{max_chars}"
    text = cache.get(key)
    if text is None:
        try:
            from pypdf import PdfReader

            with fieldfile.open("rb") as fh:
                reader = PdfReader(fh)
                parts, total = [], 0
                for page_no, page in enumerate(reader.pages, start=1):
                    t = (page.extract_text() or "").strip()
                    if t:
                        parts.append(f"[стр. {page_no}] {t}")
                        total += len(t)
                    if total >= max_chars:
                        break
            text = "\n".join(parts)[:max_chars]
        except Exception:  # noqa: BLE001
            text = ""
        cache.set(key, text, 3600)
    return text


def validate_attachment(f):
    import os

    from apps.core.validators import SIGNATURES

    ext = os.path.splitext(f.name)[1].lower()
    if f.size > MAX_ATTACH_MB * 1024 * 1024:
        raise ValidationError(f"Файл больше {MAX_ATTACH_MB} МБ.")
    if ext in ATTACH_IMAGE or ext == ".pdf":
        head = f.read(16)
        f.seek(0)
        if ext in SIGNATURES and not any(head.startswith(sig) for sig in SIGNATURES[ext]):
            raise ValidationError("Содержимое файла не соответствует расширению.")
        return ATTACH_IMAGE.get(ext, "application/pdf")
    if ext in ATTACH_TEXT:
        if f.size > 300 * 1024:
            raise ValidationError("Текстовый файл больше 300 КБ.")
        return "text/plain"
    raise ValidationError("Можно прикрепить изображение (PNG, JPG, WEBP, GIF), PDF или текстовый файл.")


def attachment_blocks(attachments):
    import base64

    blocks = []
    for a in attachments:
        with a.file.open("rb") as fh:
            data = fh.read()
        if a.mime.startswith("image/"):
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": a.mime, "data": base64.standard_b64encode(data).decode()}})
        elif a.mime == "application/pdf":
            blocks.append({"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": base64.standard_b64encode(data).decode()},
                           "title": a.name[:200]})
        else:
            blocks.append({"type": "text", "text": f"Файл «{a.name}»:\n{data.decode('utf-8', errors='replace')}"})
    return blocks


def check_daily_limit(user):
    limit = PlatformSettings.load().ai_daily_message_limit
    used = AIMessage.objects.filter(conversation__user=user, role="user", created_at__date=timezone.localdate()).count()
    if limit and used >= limit:
        raise ValidationError(f"Достигнут дневной лимит сообщений AI ({limit}). Попробуйте завтра.")


def system_prompt(conv):
    user = conv.user
    text = prompts.BASE.format(language_name=prompts.LANGUAGE_NAMES.get(conv.language, "русский"),
                               user_name=user.display_name, role=user.get_role_display())
    if conv.context == "school":
        return text + school_context(conv)
    text += "\n\nКонтекст: LEARNING — дополнительное обучение на платформе «Горизонт» (не школьная программа)."
    if conv.book_id:
        text += f"\n\nКнига из цифровой библиотеки: «{conv.book.title}» ({conv.book.author}).\n<book>\n{pdf_excerpt(conv.book.pdf)}\n</book>"
    if conv.course:
        text += f"\n\nКонтекст: курс «{conv.course.title}» (уровень: {conv.course.get_level_display()}). Описание курса: {conv.course.description[:3000]}"
        lessons = ", ".join(conv.course.lessons.filter(is_published=True).values_list("title", flat=True)[:60])
        if lessons:
            text += f"\nУроки курса: {lessons}."
    if conv.lesson:
        text += f"\n\nТекущий урок: «{conv.lesson.title}». {conv.lesson.summary}\nМатериал урока:\n<lesson>\n{conv.lesson.content[:LESSON_CONTEXT_CHARS]}\n</lesson>\nОпирайся на материал урока, когда отвечаешь."
    return text


def school_context(conv):
    from apps.school.services import profile_for

    profile = profile_for(conv.user)
    cls = profile.school_class if profile else None
    parts = ["\n\nКонтекст: SCHOOL — школьная программа ученика (не дополнительные курсы «Горизонт»)."]
    if cls:
        parts.append(f"Ученик {cls.grade} класса, язык обучения: {cls.get_language_display()}. Объясняй на уровне {cls.grade} класса, "
                     "по школьной программе, без материала старших классов, если ученик сам не попросит.")
    if conv.school_subject_id:
        parts.append(f"Школьный предмет: {conv.school_subject.name}.")
    hw = conv.school_homework
    if hw:
        parts.append(f"Домашнее задание ({hw.subject.name}, срок {hw.due_date:%d.%m.%Y}): «{hw.title}». {hw.description[:4000]}\n"
                     "Помоги понять задание и ход решения, но не выдавай готовое решение целиком для сдачи — веди ученика вопросами и подсказками.")
    tb = conv.school_textbook
    if tb:
        excerpt = pdf_excerpt(tb.pdf)
        parts.append(f"Учебник: «{tb.title}» ({tb.grade} кл.). " + (f"Фрагменты учебника:\n<textbook>\n{excerpt}\n</textbook>\n"
                                                                    "Опирайся на учебник и ссылайся на страницы." if excerpt else ""))
    return "\n".join(parts)


def _history(conv):
    msgs = list(conv.messages.order_by("-created_at", "-id").prefetch_related("attachments")[:HISTORY_LIMIT])[::-1]
    out = []
    for i, m in enumerate(msgs):
        names = [a.name for a in m.attachments.all()]
        content = m.content + (f"\n[Вложения: {', '.join(names)}]" if names else "")
        if i == len(msgs) - 1 and m.role == "user" and names:
            content = attachment_blocks(m.attachments.all()) + [{"type": "text", "text": m.content}]
        if out and out[-1]["role"] == m.role and isinstance(out[-1]["content"], str) and isinstance(content, str):
            out[-1]["content"] += "\n\n" + content
        else:
            out.append({"role": m.role, "content": content})
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def validate_context(user, course=None, lesson=None):
    if lesson and (not lesson.course.can_view_content(user) or (course and lesson.course_id != course.id)):
        raise PermissionDenied
    if course and not course.can_view_content(user):
        raise PermissionDenied


def send_message(conv, text, mode, files=()):
    """Persist the user message (+attachments), call ChatGPT (OpenAI), persist and return the assistant message."""
    from .models import AIAttachment

    check_daily_limit(conv.user)
    text = text.strip()[:8000]
    if not text and not files:
        raise ValidationError("Пустое сообщение.")
    text = text or "Посмотри вложение и помоги разобраться."
    if mode not in AIConversation.Mode.values:
        mode = AIConversation.Mode.CHAT
    mimes = [validate_attachment(f) for f in files[:4]]
    user_msg = AIMessage.objects.create(conversation=conv, role="user", content=text, mode=mode)
    for f, mime in zip(files[:4], mimes):
        AIAttachment.objects.create(message=user_msg, file=f, name=f.name[:255], mime=mime, size=f.size)
    if conv.title in ("", "New conversation"):
        conv.title = text[:80]
    conv.mode = mode
    conv.save(update_fields=["title", "mode", "updated_at"])
    try:
        if mode == "quiz":
            reply = _quiz(conv, text)
        elif mode == "videos":
            reply = _videos(conv, text)
        else:
            system = system_prompt(conv) + "\n\nРежим: " + prompts.MODES.get(mode, "")
            content, usage = llm.complete(system, _history(conv))
            reply = AIMessage.objects.create(conversation=conv, role="assistant", content=content, mode=mode, **usage)
    except Exception:
        user_msg.delete()  # keep history consistent so the user can retry
        raise
    from apps.gamification.services import evaluate_achievements

    evaluate_achievements(conv.user, ["ai_questions"])
    return reply


def _quiz(conv, text):
    system = system_prompt(conv) + (
        "\n\nСоставь тест по запросу ученика: 5–8 вопросов (если не указано иное), в основном с одним правильным ответом, "
        "можно 1–2 с несколькими ответами и 1 со свободным ответом. Для вопросов с вариантами дай 4 варианта; для свободного "
        "ответа options — пустой массив, а answer — короткий эталон. В explanation — пояснение правильного ответа.")
    data, usage = llm.complete_json(system, [{"role": "user", "content": text}], prompts.QUIZ_SCHEMA, max_tokens=12000)
    lines = [f"### 📝 {data['title']}", "", f"Тест из {len(data['questions'])} вопросов готов — отвечайте прямо здесь."]
    return AIMessage.objects.create(conversation=conv, role="assistant", content="\n".join(lines), mode="quiz", data={"quiz": data}, **usage)


def _videos(conv, text):
    system = system_prompt(conv) + (
        "\n\nУченик хочет видео по теме. Сформулируй один короткий поисковый запрос для YouTube (на языке, на котором больше "
        "всего качественных образовательных видео по теме, обычно английский или русский) и 1–2 предложения вступления на языке ответа.")
    data, usage = llm.complete_json(system, [{"role": "user", "content": text}], prompts.TOPIC_SCHEMA, max_tokens=1000)
    try:
        videos = youtube.search(data["query"], language=conv.language, max_results=6)
        payload = {"videos": [{"id": v.youtube_id, "title": v.title, "channel": v.channel_title, "thumb": v.thumbnail_url,
                               "duration": v.duration_display} for v in videos], "query": data["query"]}
        content = data["intro"]
    except youtube.YouTubeUnavailable:
        payload = {"videos": [], "query": data["query"], "error": "youtube_not_configured"}
        content = data["intro"] + "\n\n> ⚠️ Поиск видео недоступен: администратор не настроил YOUTUBE_API_KEY."
    except youtube.YouTubeError as exc:
        payload = {"videos": [], "query": data["query"], "error": str(exc)}
        content = data["intro"] + f"\n\n> ⚠️ {exc}"
    return AIMessage.objects.create(conversation=conv, role="assistant", content=content, mode="videos", data=payload, **usage)


def quiz_to_exam(message, course, user):
    """Teacher converts an AI-generated quiz into a draft Exam (unpublished, editable)."""
    from apps.assessments.models import Answer, Exam, Question

    if not course.can_manage(user) or message.conversation.user_id != user.id:
        raise PermissionDenied
    quiz = (message.data or {}).get("quiz")
    if not quiz:
        raise ValidationError("В сообщении нет теста.")
    exam = Exam.objects.create(course=course, title=quiz["title"][:200], created_by=user, is_published=False,
                               description="Сгенерировано AI Teacher. Проверьте вопросы перед публикацией.")
    for i, q in enumerate(quiz["questions"]):
        kind = q["kind"] if q["kind"] in ("single", "multiple", "text") else "single"
        question = Question.objects.create(exam=exam, text=q["text"], kind=kind, order=i + 1, points=1,
                                           reference_answer=(q.get("answer") or "")[:500] if kind == "text" else "",
                                           explanation=q.get("explanation", ""))
        if kind != "text":
            Answer.objects.bulk_create([Answer(question=question, text=o["text"][:500], is_correct=o["correct"], order=j)
                                        for j, o in enumerate(q.get("options", []))])
    return exam


def generate_recommendations(user):
    from apps.assessments.models import Grade
    from apps.courses.models import CourseEnrollment, LearningProgress

    check_daily_limit(user)
    lines = []
    for e in user.enrollments.filter(status__in=CourseEnrollment.ACTIVE_STATUSES).select_related("course"):
        agg = Grade.objects.filter(student=user, course=e.course).aggregate(s=Sum("score"), m=Sum("max_score"))
        grade = f"{round(float(agg['s']) * 100 / float(agg['m']))}%" if agg["m"] else "нет оценок"
        done = LearningProgress.objects.filter(student=user, lesson__course=e.course, completed=True).values_list("lesson__title", flat=True)
        todo = e.course.lessons.filter(is_published=True).exclude(progress__student=user, progress__completed=True).values_list("title", flat=True)[:5]
        lines.append(f"- Курс «{e.course.title}»: прогресс {e.progress_percent()}%, средний балл {grade}; пройдено: {', '.join(list(done)[-5:]) or '—'}; следующие уроки: {', '.join(todo) or '—'}")
    weak = Grade.objects.filter(student=user).select_related("course").order_by("created_at")[:30]
    weak_lines = [f"{g.title} ({g.course.title}): {g.percent}%" for g in weak if g.percent < 70]
    context = "\n".join(lines) or "Ученик пока не записан на курсы."
    system = prompts.BASE.format(language_name=prompts.LANGUAGE_NAMES.get(user.preferred_language, "русский"),
                                 user_name=user.display_name, role=user.get_role_display())
    prompt = (f"Данные об обучении ученика:\n{context}\nСлабые результаты: {'; '.join(weak_lines) or 'нет'}\n"
              f"Цели ученика: {getattr(user.student_profile, 'learning_goals', '') or 'не указаны'}\n\n"
              "Дай 3–5 конкретных рекомендаций на ближайшую неделю (что повторить, какой урок пройти, что спросить у AI Teacher), "
              "коротко, списком, с мотивирующим тоном.")
    content, _usage = llm.complete(system, [{"role": "user", "content": prompt}], max_tokens=2000)
    return AIRecommendation.objects.create(user=user, content=content)


def explain_video(video, language="ru", cues=None):
    transcript = " ".join(c["text"] for c in (cues or []))[:120000]
    lang = prompts.LANGUAGE_NAMES.get(language, "русский")
    source = f"Расшифровка/субтитры видео:\n<transcript>\n{transcript}\n</transcript>" if transcript else \
        f"Субтитров нет, есть только описание:\n{video.description[:4000]}"
    system = (f"Ты — AI-преподаватель. Объясни содержание образовательного видео на языке: {lang}, так, чтобы его можно было "
              "понять, только слушая (текст будет озвучен синтезатором речи). Без Markdown, без таблиц и списков с символами; "
              "короткие предложения, естественная устная речь. 6–12 абзацев: о чём видео, ключевые идеи по порядку, примеры, вывод.")
    content, _usage = llm.complete(system, [{"role": "user", "content": f"Видео: «{video.title}» ({video.channel_title}).\n{source}"}], max_tokens=4000)
    return content
