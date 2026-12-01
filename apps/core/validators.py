"""Upload validation: extension whitelist, size limit and magic-byte sniffing."""
import os

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

DOCUMENT_EXTENSIONS = {
    ".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".odt", ".odp", ".ods",
    ".txt", ".md", ".csv", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".webp",
    ".py", ".js", ".html", ".css", ".java", ".c", ".cpp", ".ipynb",
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
SUBTITLE_EXTENSIONS = {".srt", ".vtt"}
MEDIA_EXTENSIONS = {".mp3", ".wav", ".m4a", ".ogg", ".webm", ".mp4", ".mpeg", ".mpga"}
BLOCKED_EXTENSIONS = {".exe", ".bat", ".cmd", ".sh", ".msi", ".dll", ".com", ".scr", ".jar", ".php", ".svg"}

# Magic numbers for formats where the extension must match the content.
SIGNATURES = {
    ".pdf": [b"%PDF"],
    ".png": [b"\x89PNG\r\n\x1a\n"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".gif": [b"GIF87a", b"GIF89a"],
    ".webp": [b"RIFF"],
    ".zip": [b"PK\x03\x04", b"PK\x05\x06"],
    ".docx": [b"PK\x03\x04"],
    ".pptx": [b"PK\x03\x04"],
    ".xlsx": [b"PK\x03\x04"],
    ".odt": [b"PK\x03\x04"],
    ".odp": [b"PK\x03\x04"],
    ".ods": [b"PK\x03\x04"],
    ".doc": [b"\xd0\xcf\x11\xe0"],
    ".ppt": [b"\xd0\xcf\x11\xe0"],
    ".xls": [b"\xd0\xcf\x11\xe0"],
}
EXECUTABLE_SIGNATURES = [b"MZ", b"\x7fELF", b"#!"]


def _ext(f):
    return os.path.splitext(getattr(f, "name", "") or "")[1].lower()


def _head(f, n=16):
    try:
        pos = f.tell()
    except Exception:  # pragma: no cover
        pos = 0
    f.seek(0)
    data = f.read(n)
    f.seek(pos)
    return data or b""


def _validate(f, allowed, max_mb=None):
    if not f:
        return
    ext = _ext(f)
    if ext in BLOCKED_EXTENSIONS or ext not in allowed:
        raise ValidationError(_("Недопустимый тип файла: %(ext)s"), params={"ext": ext or "?"})
    max_mb = max_mb or settings.MAX_UPLOAD_SIZE_MB
    size = getattr(f, "size", 0) or 0
    if size > max_mb * 1024 * 1024:
        raise ValidationError(_("Файл слишком большой (максимум %(mb)s МБ)."), params={"mb": max_mb})
    head = _head(f)
    if any(head.startswith(sig) for sig in EXECUTABLE_SIGNATURES) and ext not in {".py", ".sh", ".txt", ".md"}:
        raise ValidationError(_("Исполняемые файлы запрещены."))
    if ext in SIGNATURES and not any(head.startswith(sig) for sig in SIGNATURES[ext]):
        raise ValidationError(_("Содержимое файла не соответствует расширению %(ext)s."), params={"ext": ext})


def validate_document_file(f):
    _validate(f, DOCUMENT_EXTENSIONS)


def validate_image_file(f):
    _validate(f, IMAGE_EXTENSIONS, max_mb=5)


def validate_subtitle_file(f):
    _validate(f, SUBTITLE_EXTENSIONS, max_mb=5)


def validate_media_file(f):
    _validate(f, MEDIA_EXTENSIONS, max_mb=200)
