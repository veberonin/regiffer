# Деплой @TokToStickerBot

## Что нужно от вас

1. Создать бота: [@BotFather](https://t.me/BotFather) → `/newbot` → имя и юзернейм
   `TokToStickerBot` → получить токен вида `1234567890:AA…`.
2. Положить токен в `.env` (`BOT_TOKEN=…`). В репозиторий `.env` не коммитится —
   он в `.gitignore`.
3. Рекомендуемые настройки у @BotFather:
   * `/setdescription` — «Делаю из стикеров TikTok стикеры и гифки для Telegram»;
   * `/setabouttext` — короткое описание для профиля;
   * `/setuserpic` — аватарка;
   * `/setprivacy` — не важно, бот работает в личке;
   * команды подтягиваются автоматически при старте (`set_my_commands`).

## Вариант 1 (рекомендуемый): VPS + Docker

Подойдёт любая машина 1 vCPU / 1 GB RAM / 10 GB диска: Hetzner CX22, Timeweb,
Aeza, VDSina — от 3–5 € в месяц. Почему именно так:

* кодирование VP9 упирается в CPU — на бесплатных PaaS-тарифах оно упирается в лимиты;
* yt-dlp с датацентровых IP иногда получает капчу — на своём сервере можно
  добавить прокси или cookies, на PaaS такой свободы нет;
* SQLite нужен постоянный диск, у PaaS он часто платный;
* бесплатные тарифы засыпают, а бот на long polling должен жить всегда.

```bash
# на сервере
sudo apt update && sudo apt install -y docker.io docker-compose-plugin git
git clone https://github.com/veberonin/regiffer.git
cd regiffer
cp .env.example .env
nano .env                 # вставить BOT_TOKEN
docker compose up -d --build
docker compose logs -f    # должно быть «Запускаю @TokToStickerBot»
```

Обновление:

```bash
git pull && docker compose up -d --build
```

## Вариант 2: systemd без Docker

```bash
git clone https://github.com/veberonin/regiffer.git /opt/regiffer
cd /opt/regiffer
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env && nano .env
sudo cp deploy/regiffer.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now regiffer
journalctl -u regiffer -f
```

## Вариант 3: Railway / Fly.io

Работает «из коробки» — в репозитории есть `Dockerfile`. Нужно:

* переменная окружения `BOT_TOKEN`;
* постоянный том для `/data` (иначе список паков потеряется при рестарте;
  сами паки в Telegram не пропадут, но бот перестанет знать о них и заведёт новый);
* тариф без засыпания.

## Эксплуатация

* Логи: `docker compose logs -f` или `journalctl -u regiffer -f`.
* Временные файлы лежат в `WORK_DIR` и чистятся сами (TTL задачи — 30 минут).
* База: `data/regiffer.db`, бэкап — просто копия файла.
* Нагрузка: одна конвертация занимает ~5–15 секунд CPU. На 1 vCPU это примерно
  4–10 стикеров в минуту. Если понадобится больше — выносим кодирование
  в очередь воркеров, место для этого предусмотрено (`services/jobs.py`).
