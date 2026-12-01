#!/usr/bin/env bash
# =====================================================================
#  Горизонт — установка на сервер (OVH VPS-1: Ubuntu 26.04 или 24.04 LTS)
#    sudo bash deploy/install.sh
#  Можно запускать повторно: существующий .env, база и файлы сохраняются.
#  Перед запуском A-записи домена и www.домена должны указывать на IP сервера.
#  Без вопросов: DOMAIN=gorizont.tj ACME_EMAIL=me@mail.tj ENABLE_UFW=yes sudo -E bash deploy/install.sh
# =====================================================================
set -euo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f docker-compose.server.yml"
say() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[!] %s\033[0m\n' "$*"; }

[ "$(id -u)" -eq 0 ] || { echo "Запустите через sudo: sudo bash deploy/install.sh"; exit 1; }

# ---------- 1. Проверка системы ----------
. /etc/os-release
say "Система: ${PRETTY_NAME:-?}"
case "${ID:-}:${VERSION_ID:-}" in
  ubuntu:26.04|ubuntu:24.04) ;;
  ubuntu:*) warn "Проверено на Ubuntu 26.04 и 24.04. На ${VERSION_ID} установка может не пройти." ;;
  *) echo "Нужна Ubuntu 24.04 или 26.04."; exit 1 ;;
esac
MEM_MB=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
[ "$MEM_MB" -ge 3500 ] || warn "Памяти ${MEM_MB} МБ — рассчитано на 4 ГБ, возможны нехватка памяти и медленная работа."

# ---------- 2. Docker из официального репозитория ----------
if ! docker compose version >/dev/null 2>&1; then
  say "Устанавливаю Docker (официальный репозиторий download.docker.com)"
  if ! curl -fsSI "https://download.docker.com/linux/ubuntu/dists/${VERSION_CODENAME}/Release" >/dev/null; then
    echo "Docker ещё не выпустил пакеты для Ubuntu ${VERSION_ID} (${VERSION_CODENAME}). Переустановите сервер на Ubuntu 24.04 LTS."; exit 1
  fi
  apt-get update -q
  apt-get install -y -q ca-certificates curl
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  systemctl enable --now docker
else
  say "Docker уже установлен: $(docker --version)"
fi
command -v openssl >/dev/null || apt-get install -y -q openssl
command -v dig >/dev/null || apt-get install -y -q dnsutils >/dev/null 2>&1 || true

# ---------- 3. Swap 2 ГБ (запас для 4 ГБ RAM) ----------
if ! swapon --show | grep -q .; then
  say "Создаю swap 2 ГБ"
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  echo 'vm.swappiness=10' > /etc/sysctl.d/99-gorizont.conf && sysctl -q -p /etc/sysctl.d/99-gorizont.conf
fi

# ---------- 4. .env (секреты генерируются один раз) ----------
rnd() { openssl rand -base64 64 | tr -dc 'A-Za-z0-9' | head -c "$1"; }
setkey() { # добавить ключ, только если его ещё нет
  grep -q "^$1=" .env || echo "$1=$2" >> .env
}
if [ ! -f .env ]; then
  DOMAIN="${DOMAIN:-}"; ACME_EMAIL="${ACME_EMAIL:-}"
  [ -n "$DOMAIN" ] || read -rp "Домен сайта (например gorizont.tj): " DOMAIN
  [ -n "$ACME_EMAIL" ] || read -rp "E-mail для сертификата HTTPS (Let's Encrypt): " ACME_EMAIL
  DOMAIN="${DOMAIN#http*://}"; DOMAIN="${DOMAIN%%/*}"
  PUBLIC_IP="${PUBLIC_IP:-$(curl -4fsS --max-time 5 https://api.ipify.org || hostname -I | awk '{print $1}')}"
  umask 077
  cat > .env <<ENV
# ---- Сгенерировано deploy/install.sh $(date +%F). Не публикуйте этот файл. ----
DOMAIN=$DOMAIN
ACME_EMAIL=$ACME_EMAIL
PUBLIC_IP=$PUBLIC_IP
DEBUG=False
TIME_ZONE=Asia/Dushanbe
SECRET_KEY=$(rnd 64)
FIELD_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')
ALLOWED_HOSTS=$DOMAIN,www.$DOMAIN
CSRF_TRUSTED_ORIGINS=https://$DOMAIN,https://www.$DOMAIN
SECURE_COOKIES=True
SECURE_HSTS_SECONDS=86400
POSTGRES_PASSWORD=$(rnd 32)
TURN_HOST=$DOMAIN
TURN_SECRET=$(rnd 48)
WEBRTC_ICE_SERVERS=[]
DEFAULT_FROM_EMAIL=Горизонт <no-reply@$DOMAIN>
LOG_LEVEL=INFO

# ===== Интеграции (вставьте свои ключи и выполните: sudo bash deploy/update.sh) =====
# ChatGPT (OpenAI API): platform.openai.com → API keys
OPENAI_API_KEY=
OPENAI_MODEL=gpt-5.4-mini
OPENAI_REASONING_EFFORT=low
# YouTube Data API v3: console.cloud.google.com → Credentials → API key
YOUTUBE_API_KEY=
# eDonish: публичного API нет; заполняется только после получения официального доступа
EDONISH_OFFICIAL_CLIENT=

# ===== Необязательно =====
STT_ENABLED=False
# EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend
# EMAIL_HOST=
# EMAIL_PORT=587
# EMAIL_HOST_USER=
# EMAIL_HOST_PASSWORD=
# EMAIL_USE_TLS=True
ENV
  chmod 600 .env
  say "Создан .env — секреты сгенерированы автоматически"
else
  say ".env уже есть — использую его (новые параметры добавлю, старые не трогаю)"
  DOMAIN="$(grep -m1 '^DOMAIN=' .env | cut -d= -f2-)"
  setkey TURN_HOST "$DOMAIN"
  setkey TURN_SECRET "$(rnd 48)"
  setkey OPENAI_API_KEY ""
  setkey OPENAI_MODEL "gpt-5.4-mini"
  setkey YOUTUBE_API_KEY ""
  setkey STT_ENABLED "False"
  sed -i 's/^WEBRTC_ICE_SERVERS=.*credential.*/WEBRTC_ICE_SERVERS=[]/' .env  # старый постоянный пароль TURN больше не нужен
  chmod 600 .env
fi
DOMAIN="$(grep -m1 '^DOMAIN=' .env | cut -d= -f2-)"
PUBLIC_IP="$(grep -m1 '^PUBLIC_IP=' .env | cut -d= -f2-)"

# ---------- 5. Проверка DNS ----------
RESOLVED="$(getent ahostsv4 "$DOMAIN" | awk 'NR==1{print $1}' || true)"
if [ "$RESOLVED" != "$PUBLIC_IP" ]; then
  warn "DNS: $DOMAIN → ${RESOLVED:-не найден}, а IP сервера $PUBLIC_IP. HTTPS-сертификат выпустится, когда A-запись обновится."
else
  say "DNS в порядке: $DOMAIN → $PUBLIC_IP"
fi

# ---------- 6. Firewall ----------
if command -v ufw >/dev/null; then
  if ufw status | grep -q "Status: active" || [ "${ENABLE_UFW:-}" = "yes" ]; then DO_UFW=yes
  elif [ -t 0 ]; then read -rp "Включить firewall ufw (SSH 22, HTTP/HTTPS, TURN)? [Y/n] " A; [[ "${A:-Y}" =~ ^[YyДд] ]] && DO_UFW=yes || DO_UFW=no
  else DO_UFW=no; fi
  if [ "$DO_UFW" = yes ]; then
    say "Настраиваю ufw"
    ufw allow OpenSSH >/dev/null; ufw allow 22/tcp >/dev/null
    ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw allow 443/udp >/dev/null
    ufw allow 3478/tcp >/dev/null; ufw allow 3478/udp >/dev/null; ufw allow 49160:49200/udp >/dev/null
    ufw --force enable >/dev/null
  fi
fi

# ---------- 7. Сборка и запуск ----------
say "Проверяю конфигурацию Compose"
$COMPOSE config -q
say "Собираю и запускаю контейнеры (первый раз 3–6 минут)"
$COMPOSE up -d --build --remove-orphans

say "Жду, пока сайт станет здоровым"
for _ in $(seq 1 60); do
  st="$(docker inspect -f '{{.State.Health.Status}}' "$($COMPOSE ps -q web)" 2>/dev/null || true)"
  [ "$st" = healthy ] && break; sleep 5
done
[ "${st:-}" = healthy ] || { warn "Сайт не стал healthy. Логи: $COMPOSE logs --tail 100 web"; exit 1; }

# ---------- 8. Главный администратор ----------
ADMINS="$($COMPOSE exec -T web python manage.py shell -c "from apps.accounts.models import User;print(User.objects.filter(is_superuser=True).count())" 2>/dev/null | tail -1)"
if [ "$ADMINS" = "0" ]; then
  say "Создайте главного администратора"
  $COMPOSE exec web python manage.py createsuperuser
  $COMPOSE exec -T web python manage.py shell -c "from apps.accounts.models import User;User.objects.filter(is_superuser=True).update(role='admin')"
fi

say "Готово: https://$DOMAIN"
echo "  Сертификат HTTPS выпускается автоматически (обычно 1–2 минуты после верной DNS-записи)."
echo "  Проверка:   sudo bash deploy/check.sh"
echo "  Ключи API:  nano .env  →  sudo bash deploy/update.sh"
echo "  Бэкап:      sudo bash deploy/backup.sh      Восстановление: sudo bash deploy/restore.sh <файл>"
