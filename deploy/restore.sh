#!/usr/bin/env bash
# Восстановление из резервной копии:
#   sudo bash deploy/restore.sh backups/db_2026-12-01_03-00.sql.gz [backups/media_2026-12-01_03-00.tar.gz]
# ВНИМАНИЕ: текущие данные базы будут заменены данными из копии.
set -euo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f docker-compose.server.yml"
DB="${1:-}"; MEDIA="${2:-}"
[ -f "$DB" ] || { echo "Укажите файл копии базы: sudo bash deploy/restore.sh backups/db_....sql.gz [backups/media_....tar.gz]"; exit 1; }
gzip -t "$DB"
read -rp "Заменить текущую базу данными из $DB? Введите YES: " A
[ "$A" = "YES" ] || { echo "Отменено."; exit 1; }
echo "==> Страховочная копия текущего состояния"; bash deploy/backup.sh
$COMPOSE stop web worker
echo "==> Восстанавливаю базу"
gunzip -c "$DB" | $COMPOSE exec -T db psql -q -v ON_ERROR_STOP=1 -U gorizont -d gorizont >/dev/null
if [ -n "$MEDIA" ]; then
  [ -f "$MEDIA" ] || { echo "Нет файла $MEDIA"; exit 1; }
  echo "==> Восстанавливаю файлы"
  $COMPOSE run --rm -T --no-deps --entrypoint sh web -c "rm -rf /app/media/* && tar xzf - -C /app" < "$MEDIA"
fi
$COMPOSE up -d web worker
echo "==> Восстановлено."
