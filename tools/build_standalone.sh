#!/usr/bin/env bash
# Собирает автономный архив Gorizont_standalone.zip: без PostgreSQL/Redis/Docker, пакеты Python внутри.
# Использование: bash tools/build_standalone.sh [папка_с_колёсами]
set -euo pipefail
cd "$(dirname "$0")/.."
WHEELS="${1:-}"
OUT="$(mktemp -d)"; DST="$OUT/gorizont_standalone"
git archive --format=tar --prefix=gorizont_standalone/ HEAD | tar -x -C "$OUT"
cd "$DST"
sed -i 's/"config.settings.dev"/"config.settings.standalone"/' manage.py config/asgi.py config/wsgi.py config/celery.py
rm -rf deploy docker-compose.yml docker-compose.server.yml Dockerfile .dockerignore tools .env.example
grep -v -iE "^(psycopg|redis|channels-redis)" requirements.txt > requirements-standalone.txt
cp standalone/start.sh standalone/start.bat standalone/ЗАПУСК.txt . && chmod +x start.sh && rm -rf standalone
if [ -n "$WHEELS" ]; then mkdir -p wheels && cp "$WHEELS"/*.whl wheels/; fi
# Файлы лежат в корне архива: при распаковке получается ОДНА папка (без «папки в папке»)
cd "$DST" && zip -qr -X "$OUT/Gorizont.zip" .
echo "$OUT/Gorizont.zip"
