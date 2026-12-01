"""ChatGPT (OpenAI API) client used by AI Teacher, quizzes, subtitle translation and video explanations.

The rest of the app builds messages with neutral content blocks:
    {"type": "text", "text": ...}
    {"type": "image", "source": {"type": "base64", "media_type": ..., "data": ...}}
    {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": ...}, "title": ...}
and this module converts them to the Chat Completions format. The API key stays on the server:
it is read from settings (i.e. .env) and is never logged or sent to the browser.
"""
import json
import logging

import openai
from django.conf import settings

logger = logging.getLogger(__name__)


class AIUnavailable(Exception):
    """AI is not configured (no OPENAI_API_KEY)."""


class AIError(Exception):
    """A user-presentable AI failure."""


def is_configured():
    return bool(settings.OPENAI_API_KEY)


def _client():
    if not is_configured():
        raise AIUnavailable("OPENAI_API_KEY is not set")
    kwargs = {"api_key": settings.OPENAI_API_KEY, "timeout": 180.0, "max_retries": 2}
    if settings.OPENAI_BASE_URL:
        kwargs["base_url"] = settings.OPENAI_BASE_URL
    if settings.OPENAI_ORG_ID:
        kwargs["organization"] = settings.OPENAI_ORG_ID
    if settings.OPENAI_PROJECT_ID:
        kwargs["project"] = settings.OPENAI_PROJECT_ID
    return openai.OpenAI(**kwargs)


def _part(block):
    kind = block.get("type")
    if kind == "text":
        return {"type": "text", "text": block["text"]}
    src = block.get("source") or {}
    if kind == "image":
        return {"type": "image_url", "image_url": {"url": f"data:{src['media_type']};base64,{src['data']}"}}
    if kind == "document":
        return {"type": "file", "file": {"filename": (block.get("title") or "document.pdf")[:200],
                                         "file_data": f"data:{src.get('media_type', 'application/pdf')};base64,{src['data']}"}}
    raise ValueError(f"unsupported content block: {kind}")


def to_openai_messages(system, messages):
    out = [{"role": "system", "content": system}] if system else []
    for m in messages:
        content = m["content"]
        if isinstance(content, list):
            parts = [_part(b) for b in content]
            if m["role"] == "assistant":  # assistant turns accept text only
                content = "\n".join(p["text"] for p in parts if p["type"] == "text")
            else:
                content = parts
        out.append({"role": m["role"], "content": content})
    return out


def complete(system, messages, *, max_tokens=None, schema=None, effort=None):
    """Run one Chat Completions call. Returns (text, usage dict). Raises AIUnavailable / AIError."""
    client = _client()
    kwargs = dict(model=settings.OPENAI_MODEL, messages=to_openai_messages(system, messages),
                  max_completion_tokens=max_tokens or settings.AI_MAX_TOKENS)
    reasoning = effort or settings.OPENAI_REASONING_EFFORT
    if reasoning:
        kwargs["reasoning_effort"] = reasoning
    if schema:
        kwargs["response_format"] = {"type": "json_schema", "json_schema": {"name": "result", "schema": schema, "strict": False}}
    try:
        resp = client.chat.completions.create(**kwargs)
    except openai.AuthenticationError as exc:
        logger.error("OpenAI auth error (status %s)", getattr(exc, "status_code", "?"))
        raise AIError("Ключ OPENAI_API_KEY недействителен. Обратитесь к администратору.") from exc
    except openai.PermissionDeniedError as exc:
        raise AIError("У ключа OpenAI нет доступа к выбранной модели (OPENAI_MODEL).") from exc
    except openai.NotFoundError as exc:
        raise AIError("Модель OPENAI_MODEL не найдена. Проверьте её название в .env.") from exc
    except openai.RateLimitError as exc:
        raise AIError("Исчерпан лимит запросов или баланс OpenAI. Попробуйте позже.") from exc
    except openai.BadRequestError as exc:
        logger.error("OpenAI bad request: %s", getattr(exc, "message", exc))
        raise AIError("Запрос к AI отклонён (неверные параметры).") from exc
    except openai.APIStatusError as exc:
        logger.error("OpenAI API error %s", exc.status_code)
        raise AIError("Сервис AI временно недоступен.") from exc
    except openai.APIConnectionError as exc:
        raise AIError("Нет соединения с сервисом AI.") from exc
    choice = resp.choices[0]
    msg = choice.message
    if getattr(msg, "refusal", None):
        raise AIError("AI отказался отвечать на этот запрос. Переформулируйте вопрос.")
    if choice.finish_reason == "content_filter":
        raise AIError("Ответ AI заблокирован фильтром безопасности. Переформулируйте вопрос.")
    text = msg.content or ""
    if choice.finish_reason == "length" and (schema or not text):
        raise AIError("Ответ AI оказался слишком длинным. Попробуйте уменьшить объём.")
    usage = {"input_tokens": getattr(resp.usage, "prompt_tokens", 0) or 0, "output_tokens": getattr(resp.usage, "completion_tokens", 0) or 0}
    return text, usage


def complete_json(system, messages, schema, **kw):
    text, usage = complete(system, messages, schema=schema, **kw)
    try:
        return json.loads(text), usage
    except json.JSONDecodeError as exc:
        raise AIError("AI вернул некорректный ответ.") from exc
