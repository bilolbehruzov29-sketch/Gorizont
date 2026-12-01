"""Subtitle parsing/serialisation and AI translation that preserves timing."""
import html
import re

from .llm import complete_json

_TS = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")
_TAG = re.compile(r"<[^>]+>")
LANG_NAMES = {"ru": "русский", "en": "английский", "tg": "таджикский", "de": "немецкий", "fr": "французский", "es": "испанский",
              "uz": "узбекский", "tr": "турецкий", "zh": "китайский", "ar": "арабский", "ja": "японский", "ko": "корейский",
              "it": "итальянский", "pt": "португальский", "uk": "украинский", "kk": "казахский", "fa": "персидский", "hi": "хинди"}


def _seconds(m):
    h, mi, s, ms = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def parse_subtitles(text):
    """Parse SRT or WebVTT into [{start, end, text}] sorted by start."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("﻿")
    cues = []
    for block in re.split(r"\n\s*\n", text):
        lines = [ln for ln in block.strip().split("\n") if ln.strip()]
        idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if idx is None:
            continue
        left, _, right = lines[idx].partition("-->")
        m1, m2 = _TS.search(left), _TS.search(right)
        if not (m1 and m2):
            continue
        body = " ".join(html.unescape(_TAG.sub("", ln)).strip() for ln in lines[idx + 1:]).strip()
        if body:
            cues.append({"start": round(_seconds(m1), 3), "end": round(_seconds(m2), 3), "text": body})
    cues.sort(key=lambda c: c["start"])
    # YouTube auto captions repeat rolling lines; drop exact consecutive duplicates
    deduped = []
    for c in cues:
        if deduped and deduped[-1]["text"] == c["text"]:
            deduped[-1]["end"] = max(deduped[-1]["end"], c["end"])
        else:
            deduped.append(c)
    return deduped


def _fmt(t, sep="."):
    h, rem = divmod(int(t), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{int(round((t - int(t)) * 1000)):03d}"


def to_vtt(cues):
    out = ["WEBVTT", ""]
    for c in cues:
        out += [f"{_fmt(c['start'])} --> {_fmt(c['end'])}", c["text"], ""]
    return "\n".join(out)


TRANSLATION_SCHEMA = {
    "type": "object",
    "properties": {"translations": {"type": "array", "items": {
        "type": "object", "properties": {"i": {"type": "integer"}, "text": {"type": "string"}},
        "required": ["i", "text"], "additionalProperties": False}}},
    "required": ["translations"], "additionalProperties": False,
}


def translate_cues(cues, source_lang, target_lang="ru", batch_size=60, progress=None):
    """Translate cue texts in batches with the surrounding context; timings are kept unchanged."""
    src = LANG_NAMES.get(source_lang[:2], source_lang or "исходный")
    dst = LANG_NAMES.get(target_lang[:2], target_lang)
    system = (
        f"Ты профессиональный переводчик образовательных видео. Переводи субтитры с языка «{src}» на язык «{dst}». "
        "Сохраняй смысл, терминологию предмета и разговорный стиль лектора. Каждая реплика — отдельная строка субтитров: "
        "переводи её целиком, не объединяй и не разделяй реплики, не добавляй пояснений. Формулы, код и имена собственные "
        "оставляй как есть. Верни перевод каждой реплики с тем же индексом i."
    )
    result, total = [], len(cues)
    for start in range(0, total, batch_size):
        chunk = cues[start:start + batch_size]
        context = " ".join(c["text"] for c in cues[max(0, start - 5):start])
        lines = "\n".join(f"{start + j}\t{c['text']}" for j, c in enumerate(chunk))
        prompt = (f"Контекст предыдущих реплик (не переводить): {context}\n\n" if context else "") + \
                 f"Реплики для перевода (формат: индекс<TAB>текст):\n{lines}"
        data, _usage = complete_json(system, [{"role": "user", "content": prompt}], TRANSLATION_SCHEMA, max_tokens=16000)
        by_i = {int(t["i"]): t["text"].strip() for t in data.get("translations", []) if str(t.get("text", "")).strip()}
        for j, c in enumerate(chunk):
            result.append({**c, "text": by_i.get(start + j, c["text"]), "missing": (start + j) not in by_i})
        if progress:
            progress(min(100, round((start + len(chunk)) * 100 / total)))
    missing = sum(1 for c in result if c.pop("missing"))
    return result, missing
