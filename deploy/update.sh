#!/usr/bin/env bash
# Обновление/применение изменений .env. Данные (база, файлы, сертификаты) живут в томах Docker и не удаляются.
#   1) распакуйте новую версию поверх папки (файл .env и папка backups сохранятся)
#   2) sudo bash deploy/update.sh
set -euo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f docker-compose.server.yml"
[ -f .env ] || { echo "Нет .env — сначала запустите deploy/install.sh"; exit 1; }
echo "==> Резервная копия перед обновлением"
bash deploy/backup.sh
echo "==> Сборка и перезапуск (миграции применяются автоматически)"
$COMPOSE config -q
$COMPOSE up -d --build --remove-orphans
for _ in $(seq 1 60); do
  st="$(docker inspect -f '{{.State.Health.Status}}' "$($COMPOSE ps -q web)" 2>/dev/null || true)"
  [ "$st" = healthy ] && break; sleep 5
done
[ "${st:-}" = healthy ] && echo "==> Готово, сайт работает." || { echo "[!] Сайт не стал healthy: $COMPOSE logs --tail 100 web"; exit 1; }
docker image prune -f >/dev/null
