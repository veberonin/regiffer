#!/usr/bin/env bash
# Установка @TokToStickerBot на чистый сервер Ubuntu/Debian одной командой.
#
#   bash <(curl -fsSL https://raw.githubusercontent.com/veberonin/regiffer/arena/01a0831b-regiffer/deploy/bootstrap.sh)
#
# Скрипт: поставит Docker, склонирует репозиторий, спросит токен,
# запустит бота и включит автозапуск при перезагрузке сервера.

set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/veberonin/regiffer.git}"
BRANCH="${BRANCH:-arena/01a0831b-regiffer}"
TARGET_DIR="${TARGET_DIR:-$HOME/regiffer}"

say() { printf "\n\033[1;36m==> %s\033[0m\n" "$1"; }
warn() { printf "\033[1;33m!  %s\033[0m\n" "$1"; }

SUDO=""
if [ "$(id -u)" -ne 0 ]; then
  command -v sudo >/dev/null || { echo "Нужен root или sudo"; exit 1; }
  SUDO="sudo"
fi

say "Обновляю пакеты и ставлю git"
$SUDO apt-get update -qq
$SUDO apt-get install -y -qq git curl ca-certificates

if ! command -v docker >/dev/null 2>&1; then
  say "Ставлю Docker"
  curl -fsSL https://get.docker.com | $SUDO sh
  $SUDO usermod -aG docker "$USER" || true
else
  say "Docker уже установлен"
fi

if docker compose version >/dev/null 2>&1; then
  COMPOSE="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE="docker-compose"
else
  say "Ставлю плагин docker compose"
  $SUDO apt-get install -y -qq docker-compose-plugin
  COMPOSE="docker compose"
fi

if [ -d "$TARGET_DIR/.git" ]; then
  say "Обновляю код в $TARGET_DIR"
  git -C "$TARGET_DIR" fetch origin "$BRANCH"
  git -C "$TARGET_DIR" checkout "$BRANCH"
  git -C "$TARGET_DIR" pull --ff-only origin "$BRANCH"
else
  say "Клонирую репозиторий в $TARGET_DIR"
  git clone --branch "$BRANCH" "$REPO_URL" "$TARGET_DIR"
fi

cd "$TARGET_DIR"

if [ -f .env ] && grep -q "^BOT_TOKEN=.\+" .env; then
  say "Файл .env с токеном уже есть — оставляю как есть"
else
  say "Нужен токен бота"
  echo "Возьмите его у @BotFather: /newbot -> имя -> юзернейм TokToStickerBot"
  echo "Вид токена: 1234567890:AAF-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
  printf "Вставьте токен и нажмите Enter: "
  read -r TOKEN
  TOKEN="$(echo "$TOKEN" | tr -d '[:space:]')"
  if ! echo "$TOKEN" | grep -Eq '^[0-9]{6,}:[A-Za-z0-9_-]{30,}$'; then
    warn "Токен выглядит странно, но записываю. Если бот не стартует — проверьте .env"
  fi
  cp -n .env.example .env
  # подставляем токен, не трогая остальные строки
  if grep -q "^BOT_TOKEN=" .env; then
    sed -i "s|^BOT_TOKEN=.*|BOT_TOKEN=$TOKEN|" .env
  else
    echo "BOT_TOKEN=$TOKEN" >> .env
  fi
  chmod 600 .env
fi

say "Собираю и запускаю контейнер"
$SUDO $COMPOSE up -d --build

say "Логи (Ctrl+C — выйти, бот продолжит работать)"
sleep 3
$SUDO $COMPOSE logs --tail 30

cat <<'EOF'

Готово. Полезные команды (выполнять в каталоге проекта):

  docker compose logs -f          логи в реальном времени
  docker compose restart          перезапустить
  docker compose down             остановить
  git pull && docker compose up -d --build    обновить до свежего кода

Автозапуск после перезагрузки сервера уже включён: в docker-compose.yml
стоит restart: unless-stopped.
EOF
