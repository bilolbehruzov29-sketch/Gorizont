"""Горизонт base settings. All secrets come from environment / .env."""
from pathlib import Path

import environ
from django.utils.translation import gettext_lazy as _

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    CSRF_TRUSTED_ORIGINS=(list, []),
    CELERY_TASK_ALWAYS_EAGER=(bool, False),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY", default="")
DEBUG = env("DEBUG")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-insecure-key-change-me"
    else:  # pragma: no cover - refuse to boot insecurely
        raise RuntimeError("SECRET_KEY must be set when DEBUG is False")

ALLOWED_HOSTS = env("ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "rest_framework",
    "channels",
    "apps.accounts",
    "apps.core",
    "apps.courses",
    "apps.live",
    "apps.assessments",
    "apps.schedule",
    "apps.notifications",
    "apps.gamification",
    "apps.ai_tutor",
    "apps.library",
    "apps.school",
    "apps.reader",
    "apps.api",
]

MIDDLEWARE = [
    "apps.core.health.HealthCheckMiddleware",
    "apps.core.health.ProxyHttpsRedirectMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.UserLanguageMiddleware",
    "apps.accounts.middleware.ActivityMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.platform",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": env.db(
        "DATABASE_URL", default="postgres://eduverse:eduverse@localhost:5432/eduverse"
    )
}
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=0)

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.EmailOrUsernameBackend"]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "core:hub"
LOGOUT_REDIRECT_URL = "core:landing"

LANGUAGE_CODE = "ru"
LANGUAGES = [("ru", _("Русский")), ("en", _("English")), ("tg", _("Тоҷикӣ"))]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = env("TIME_ZONE", default="Asia/Dushanbe")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", default=str(BASE_DIR / "media")))
# Only files under MEDIA_ROOT/public are served directly; everything else goes
# through permission-checked views (see apps.core.views.protected_media).
PUBLIC_MEDIA_PREFIX = "public/"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
MAX_UPLOAD_SIZE_MB = env.int("MAX_UPLOAD_SIZE_MB", default=25)

REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")
if REDIS_URL.strip().lower() in ("", "off", "none", "false"):  # explicit "work without Redis"
    REDIS_URL = ""
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}
    if REDIS_URL else {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
}
# Login brute-force protection
LOGIN_MAX_FAILURES = env.int("LOGIN_MAX_FAILURES", default=5)
LOGIN_LOCKOUT_SECONDS = env.int("LOGIN_LOCKOUT_SECONDS", default=900)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
# Symmetric key for encrypting third-party tokens (e.g. a future official eDonish OAuth token).
# Generate: python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
FIELD_ENCRYPTION_KEY = env("FIELD_ENCRYPTION_KEY", default="")
# eDonish: no public API exists (checked 2026-11). An official client can be plugged in here once
# Smart City Dushanbe / the Ministry grants access: dotted path to a class implementing
# apps.school.integrations.base.OfficialSchoolClient.
EDONISH_OFFICIAL_CLIENT = env("EDONISH_OFFICIAL_CLIENT", default="")
if REDIS_URL:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {"hosts": [REDIS_URL]},
        }
    }
else:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

CELERY_BROKER_URL = env("CELERY_BROKER_URL", default=REDIS_URL or "memory://")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default=REDIS_URL or None)
CELERY_TASK_ALWAYS_EAGER = env("CELERY_TASK_ALWAYS_EAGER")
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULE = {
    "live-class-reminders": {
        "task": "apps.live.tasks.send_upcoming_class_reminders",
        "schedule": 300.0,
    },
    "school-morning-digest": {
        "task": "apps.school.tasks.notify_today_lessons",
        "schedule": __import__("celery.schedules", fromlist=["crontab"]).crontab(hour=7, minute=0),
    },
    "assignment-deadline-reminders": {
        "task": "apps.assessments.tasks.send_deadline_reminders",
        "schedule": 3600.0,
    },
}

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.UserRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"user": "2000/hour", "ai": "60/hour"},
}

EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Горизонт <no-reply@gorizont.local>")

# --- External integrations: only YouTube, ChatGPT (OpenAI) and eDonish.
# All keys live only in .env on the server; features show an honest status when a key is missing.

# ChatGPT via the OpenAI API: AI Teacher, quizzes, subtitle translation, video explanations
OPENAI_API_KEY = env("OPENAI_API_KEY", default="")
OPENAI_MODEL = env("OPENAI_MODEL", default="gpt-5.4-mini")
OPENAI_REASONING_EFFORT = env("OPENAI_REASONING_EFFORT", default="low")  # none|minimal|low|medium|high; empty = model default
OPENAI_BASE_URL = env("OPENAI_BASE_URL", default="")  # empty = official https://api.openai.com/v1
OPENAI_ORG_ID = env("OPENAI_ORG_ID", default="")  # optional
OPENAI_PROJECT_ID = env("OPENAI_PROJECT_ID", default="")  # optional
AI_MAX_TOKENS = env.int("AI_MAX_TOKENS", default=8000)

# YouTube Data API v3: video search, metadata, list of caption languages
YOUTUBE_API_KEY = env("YOUTUBE_API_KEY", default="")
# Optional, OFF by default: OAuth of a channel owner to download caption text via captions.download
YOUTUBE_OAUTH_CLIENT_ID = env("YOUTUBE_OAUTH_CLIENT_ID", default="")
YOUTUBE_OAUTH_CLIENT_SECRET = env("YOUTUBE_OAUTH_CLIENT_SECRET", default="")
YOUTUBE_OAUTH_REFRESH_TOKEN = env("YOUTUBE_OAUTH_REFRESH_TOKEN", default="")

# Optional, OFF by default: speech-to-text for videos without subtitles (uses the same OPENAI_API_KEY)
STT_ENABLED = env.bool("STT_ENABLED", default=False)
OPENAI_STT_MODEL = env("OPENAI_STT_MODEL", default="whisper-1")

PROXY_HTTPS_REDIRECT = env.bool("PROXY_HTTPS_REDIRECT", default=False)

# Hosting without persistent file storage (e.g. Render Free): uploads are lost on restart/redeploy.
# When False, the UI warns every user instead of losing files silently.
MEDIA_PERSISTENT = env.bool("MEDIA_PERSISTENT", default=True)
# Optional banner for test deployments (e.g. "Тестовый режим: база удалится через 30 дней")
TEST_MODE_NOTICE = env("TEST_MODE_NOTICE", default="")

# Own TURN server (coturn, --use-auth-secret): browsers get short-lived credentials, TURN_SECRET stays on the server
TURN_HOST = env("TURN_HOST", default="")
TURN_SECRET = env("TURN_SECRET", default="")
TURN_TTL = env.int("TURN_TTL", default=6 * 3600)

# WebRTC ICE servers without secrets (JSON list). STUN works for most networks; TURN is added from TURN_*.
WEBRTC_ICE_SERVERS = env.json(
    "WEBRTC_ICE_SERVERS", default=[{"urls": ["stun:stun.l.google.com:19302"]}]
)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
    "loggers": {"django.db.backends": {"level": "WARNING"}},
}
