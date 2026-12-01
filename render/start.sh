#!/usr/bin/env bash
# Горизонт на Render: запуск веб-сервиса.
#   1) миграции базы (идемпотентно; на одном инстансе безопасно);
#   2) при RUN_CELERY_IN_WEB=1 — Celery worker+beat в этом же инстансе (он видит тот же постоянный диск);
#   3) Daphne (HTTP + WebSocket) на 0.0.0.0:$PORT.
# SIGTERM от Render передаётся обоим процессам: Daphne дорабатывает запросы, Celery — текущие задачи.
set -euo pipefail
cd "$(dirname "$0")/.."
export DJANGO_SETTINGS_MODULE="${DJANGO_SETTINGS_MODULE:-config.settings.prod}"
PORT="${PORT:-10000}"

if [ -n "${MEDIA_ROOT:-}" ]; then mkdir -p "$MEDIA_ROOT"; fi

if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
  echo "[start] применяю миграции"
  python manage.py migrate --noinput
fi

if [ "${RUN_CELERY_IN_WEB:-0}" != "1" ]; then
  echo "[start] daphne на 0.0.0.0:$PORT"
  exec daphne --proxy-headers -b 0.0.0.0 -p "$PORT" config.asgi:application
fi

echo "[start] celery (worker + beat) и daphne на 0.0.0.0:$PORT"
celery -A config worker -B -l info --pool=threads --concurrency="${CELERY_CONCURRENCY:-2}" \
  --schedule="${CELERY_BEAT_SCHEDULE_FILE:-/tmp/celerybeat-schedule}" &
CELERY_PID=$!
daphne --proxy-headers -b 0.0.0.0 -p "$PORT" config.asgi:application &
WEB_PID=$!

shutdown() {
  echo "[start] получен сигнал остановки — завершаю процессы"
  kill -TERM "$WEB_PID" "$CELERY_PID" 2>/dev/null || true
  wait "$WEB_PID" "$CELERY_PID" 2>/dev/null || true
  exit 0
}
trap shutdown TERM INT

# Если один из процессов упал — останавливаем второй, чтобы Render перезапустил инстанс целиком.
STATUS=0
wait -n "$WEB_PID" "$CELERY_PID" || STATUS=$?
echo "[start] процесс завершился с кодом $STATUS — останавливаю остальные"
kill -TERM "$WEB_PID" "$CELERY_PID" 2>/dev/null || true
wait 2>/dev/null || true
exit "$STATUS"
