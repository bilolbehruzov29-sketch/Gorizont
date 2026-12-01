#!/usr/bin/env bash
# Проверка состояния: контейнеры, DNS, HTTPS, сертификат, память, диск, последние ошибки.
set -uo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f docker-compose.server.yml"
DOMAIN="$(grep -m1 '^DOMAIN=' .env | cut -d= -f2-)"; IP="$(grep -m1 '^PUBLIC_IP=' .env | cut -d= -f2-)"
echo "== Контейнеры"; $COMPOSE ps --format 'table {{.Service}}\t{{.State}}\t{{.Health}}'
echo; echo "== DNS"; R="$(getent ahostsv4 "$DOMAIN" | awk 'NR==1{print $1}')"
[ "$R" = "$IP" ] && echo "OK  $DOMAIN → $R" || echo "ОШИБКА  $DOMAIN → ${R:-нет записи}, ожидается $IP"
echo; echo "== HTTPS"; curl -sS -o /dev/null -w "https://$DOMAIN → HTTP %{http_code}, %{time_total} с\n" "https://$DOMAIN/accounts/login/" || echo "ОШИБКА: HTTPS недоступен"
echo | openssl s_client -connect "$DOMAIN:443" -servername "$DOMAIN" 2>/dev/null | openssl x509 -noout -issuer -enddate 2>/dev/null || echo "Сертификат ещё не выпущен (смотрите: $COMPOSE logs caddy)"
echo; echo "== Ресурсы"; free -h | head -2; df -h / | tail -1
docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}'
echo; echo "== Последние ошибки сайта"; $COMPOSE logs --since 1h web 2>&1 | grep -iE "error|traceback" | tail -5 || true
