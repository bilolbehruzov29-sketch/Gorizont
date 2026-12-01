"""Автономный режим: без PostgreSQL, Redis, Docker и интернета.

Всё хранится в папке data/: база SQLite, загруженные файлы и автоматически созданные ключи.
Запуск: ./start.sh (Linux/macOS) или start.bat (Windows).
"""
import json
import os
import secrets
from base64 import urlsafe_b64encode
from pathlib import Path

DATA_DIR = Path(os.environ.get("GORIZONT_DATA_DIR", Path(__file__).resolve().parents[2] / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
_secrets_file = DATA_DIR / "secrets.json"
if _secrets_file.exists():
    _secrets = json.loads(_secrets_file.read_text())
else:
    _secrets = {"SECRET_KEY": secrets.token_urlsafe(50), "FIELD_ENCRYPTION_KEY": urlsafe_b64encode(os.urandom(32)).decode()}
    _secrets_file.write_text(json.dumps(_secrets))
    try:
        _secrets_file.chmod(0o600)
    except OSError:
        pass
for _k, _v in _secrets.items():
    os.environ.setdefault(_k, _v)
os.environ.setdefault("DEBUG", "False")

from .base import *  # noqa: E402,F401,F403
from .base import env  # noqa: E402

DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["*"])
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": DATA_DIR / "gorizont.sqlite3",
                         "OPTIONS": {"timeout": 20, "init_command": "PRAGMA journal_mode=WAL;"}}}
MEDIA_ROOT = DATA_DIR / "media"
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = None
CELERY_TASK_ALWAYS_EAGER = True
# Статика отдаётся прямо из папки static/ (collectstatic не нужен)
WHITENOISE_USE_FINDERS = True
WHITENOISE_AUTOREFRESH = True
STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
            "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = False
EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.filebased.EmailBackend")
EMAIL_FILE_PATH = DATA_DIR / "emails"
