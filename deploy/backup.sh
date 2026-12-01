#!/usr/bin/env bash
# Резервная копия базы PostgreSQL и загруженных файлов в ./backups (хранятся 14 дней).
# Копии лежат на том же диске — регулярно скачивайте их к себе:  scp -r root@СЕРВЕР:/opt/gorizont/backups .
set -euo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f docker-compose.server.yml"
umask 077
mkdir -p backups
TS="$(date +%F_%H-%M)"
$COMPOSE exec -T db pg_dump -U gorizont -d gorizont --clean --if-exists --no-owner | gzip > "backups/db_$TS.sql.gz"
$COMPOSE exec -T web tar czf - -C /app media > "backups/media_$TS.tar.gz"
gzip -t "backups/db_$TS.sql.gz"
find backups -type f -name '*.gz' -mtime +14 -delete
echo "Сохранено: backups/db_$TS.sql.gz ($(du -h "backups/db_$TS.sql.gz" | cut -f1)), backups/media_$TS.tar.gz ($(du -h "backups/media_$TS.tar.gz" | cut -f1))"
