#!/usr/bin/env bash
# Горизонт — автономный запуск (Linux / macOS). Нужен только Python 3.12–3.14.
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8000}"
PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then echo "Установите Python 3.12+ (https://www.python.org/downloads/)"; exit 1; fi

if [ ! -x .venv/bin/python ]; then
  echo "==> Создаю окружение Python (.venv)"
  "$PY" -m venv .venv
fi
if [ ! -f .venv/.installed ]; then
  echo "==> Устанавливаю пакеты"
  if [ -d wheels ] && .venv/bin/python -m pip install -q --no-index --find-links wheels -r requirements-standalone.txt; then
    echo "    установлено из папки wheels (без интернета)"
  else
    echo "    подходящих пакетов в wheels нет — скачиваю из интернета"
    .venv/bin/python -m pip install -q -r requirements-standalone.txt
  fi
  touch .venv/.installed
fi
export DJANGO_SETTINGS_MODULE=config.settings.standalone
.venv/bin/python manage.py migrate --noinput -v 0
.venv/bin/python manage.py build_locale >/dev/null
if [ "$(.venv/bin/python manage.py shell -c "from apps.accounts.models import User;print(User.objects.filter(is_superuser=True).count())" 2>/dev/null | tail -1)" = "0" ]; then
  echo
  echo "==> Первый запуск: создайте главного администратора"
  if [ -n "${DJANGO_SUPERUSER_USERNAME:-}" ]; then .venv/bin/python manage.py createsuperuser --noinput; else .venv/bin/python manage.py createsuperuser; fi
  .venv/bin/python manage.py shell -c "from apps.accounts.models import User;User.objects.filter(is_superuser=True).update(role='admin')"
  read -rp "Загрузить демо-данные (курсы, демо-школа, ученики)? [y/N] " DEMO
  if [[ "${DEMO:-}" =~ ^[YyДд] ]]; then .venv/bin/python manage.py seed_demo; fi
fi
echo
echo "=============================================="
echo "  Горизонт запущен:  http://127.0.0.1:$PORT"
echo "  Остановить: Ctrl+C"
echo "=============================================="
exec .venv/bin/python manage.py runserver "127.0.0.1:$PORT"
