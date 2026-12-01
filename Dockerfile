# Горизонт — образ приложения (web + worker). Секреты в образ не попадают: .env исключён в .dockerignore,
# а при сборке используется одноразовый SECRET_KEY только для collectstatic.
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=config.settings.prod
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libpq5 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN SECRET_KEY=build-only-not-secret python manage.py collectstatic --noinput -v 0 \
 && SECRET_KEY=build-only-not-secret python manage.py build_locale \
 && useradd -m -u 1000 gorizont && mkdir -p /app/media && chown -R gorizont /app/media
USER gorizont
EXPOSE 8000
CMD ["daphne", "--proxy-headers", "-b", "0.0.0.0", "-p", "8000", "config.asgi:application"]
