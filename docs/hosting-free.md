# Бесплатный хостинг для @TokToStickerBot + куда девать токен

## Коротко

Полностью бесплатно и круглосуточно — да, можно. Но не на PaaS-сервисах:
Heroku, Railway, Render, PythonAnywhere и Replit либо убрали бесплатные тарифы,
либо усыпляют процесс через 15 минут простоя, а бот на long polling должен жить
постоянно [8](https://habr.com/ru/companies/amvera/articles/1077548/).

Рабочие бесплатные варианты — облачные «вечные» виртуалки и свой компьютер.

| Вариант | Что даёт | Срок | Карта | Подходит нам |
|---|---|---|---|---|
| **Oracle Cloud Always Free** | 4 ядра ARM, до 24 ГБ RAM, 200 ГБ диска, 10 ТБ трафика | бессрочно | нужна для верификации, не списывают | ✅ лучший выбор |
| Google Cloud Always Free | 1 × e2-micro (2 vCPU burst, 1 ГБ), 30 ГБ | бессрочно | нужна | ✅ слабее, но хватит |
| AWS EC2 Free Tier | t3.micro | 12 месяцев | нужна | ⚠️ потом платно |
| Свой ПК / старый ноут / Raspberry Pi | сколько есть | пока включён | нет | ✅ для теста и демо заказчику |
| Fly.io | 3 машины по 256 МБ | — | нужна | ⚠️ 256 МБ мало для ffmpeg |
| Render / Railway / PythonAnywhere / Replit | — | — | — | ❌ засыпают или платно |

Наш бот кодирует видео (ffmpeg), поэтому ему нужен настоящий процессор и
постоянно работающий процесс. Oracle ARM даёт и то, и другое — и, что важно,
статический ffmpeg из зависимостей есть в сборке под ARM (`ffmpeg-linux-aarch64`),
так что ничего допиливать не придётся.

> ⚠️ Честное предупреждение про Oracle: аккаунт иногда не проходит верификацию с
> первого раза, а простаивающие инстансы Oracle может забрать. Наш бот активен,
> так что риск небольшой, но **делайте бэкап** файла `data/regiffer.db` —
> сами паки в Telegram при этом никуда не денутся.

---

## Шаг 1. Создаём бота и получаем токен

1. Открываем [@BotFather](https://t.me/BotFather) → `/newbot`.
2. Имя (видят люди): `TokToSticker`.
3. Юзернейм (должен заканчиваться на `bot`): `TokToStickerBot`.
4. BotFather пришлёт токен вида:

```
8123456789:AAF3kZq7Yy1example-token-string-xxxxxxxx
```

**Этот токен = полный доступ к боту.** Никому не пересылайте, в репозиторий не
кладите, в чат не вставляйте. Если засветили — `/revoke` у BotFather, и получите новый.

Пока вы у BotFather, полезно сразу задать:

* `/setdescription` → `Делаю из стикеров TikTok стикеры и гифки для Telegram`
* `/setabouttext` → `Стикеры и GIF из TikTok в один клик`
* `/setuserpic` → аватарка

Список команд бот пропишет сам при первом запуске.

---

## Шаг 2. Куда положить токен

Токен живёт в файле `.env` рядом с кодом. Файл уже прописан в `.gitignore`,
поэтому в GitHub он не попадёт.

```
regiffer/
├── .env.example   ← шаблон, лежит в репозитории
└── .env           ← ваш файл с токеном, только на вашей машине/сервере
```

Создаётся так:

```bash
cp .env.example .env
nano .env
```

Внутри правим одну строку (остальное можно не трогать):

```ini
BOT_TOKEN=8123456789:AAF3kZq7Yy1example-token-string-xxxxxxxx
```

Сохранить в `nano`: `Ctrl+O` → `Enter` → `Ctrl+X`.

Проверка, что всё на месте:

```bash
grep BOT_TOKEN .env      # должна быть видна строка с токеном
git status               # .env НЕ должен появляться в списке файлов
chmod 600 .env           # чтобы файл читали только вы
```

> На PaaS-платформах (если однажды переедете) файла нет — там то же самое
> задаётся в разделе Environment Variables: имя `BOT_TOKEN`, значение — токен.

---

## Шаг 3. Запуск

### Вариант А. Самый быстрый — одна команда на сервере

На чистом Ubuntu/Debian (Oracle, Google Cloud, любой VPS):

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/veberonin/regiffer/arena/01a0831b-regiffer/deploy/bootstrap.sh)
```

Скрипт сам поставит Docker, скачает код, спросит токен, создаст `.env`,
соберёт образ и запустит бота с автозапуском после перезагрузки.

### Вариант Б. Руками, по шагам

```bash
# 1. код
git clone -b arena/01a0831b-regiffer https://github.com/veberonin/regiffer.git
cd regiffer

# 2. токен
cp .env.example .env
nano .env          # вставить BOT_TOKEN

# 3. запуск
docker compose up -d --build
```

Что означает третья команда:

* `up` — поднять сервис, описанный в `docker-compose.yml`;
* `-d` — в фоне (можно закрывать SSH, бот продолжит работать);
* `--build` — собрать образ из `Dockerfile` (первый раз ~2–4 минуты).

### Как понять, что всё получилось

```bash
docker compose logs -f
```

Должно быть примерно так:

```
| INFO | app.bot | ffmpeg: /usr/local/lib/python3.12/.../ffmpeg-linux-x86_64-v7.0.2
| INFO | app.bot | Запускаю @TokToStickerBot (id=8123456789)
| INFO | aiogram.dispatcher | Start polling
```

Выйти из логов — `Ctrl+C` (бот останется работать). Теперь пишем боту в
Telegram `/start` — должна прийти инструкция.

### Повседневные команды

```bash
docker compose logs -f                      # смотреть логи
docker compose restart                      # перезапустить
docker compose down                         # остановить
git pull && docker compose up -d --build    # обновить код
docker compose exec bot python -m pytest -q # прогнать тесты внутри контейнера
```

### Без Docker (например, на своём ноутбуке)

```bash
git clone -b arena/01a0831b-regiffer https://github.com/veberonin/regiffer.git
cd regiffer
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # вставить BOT_TOKEN
python -m app
```

На Windows то же самое, только `.venv\Scripts\activate` вместо `source …`.
Бот работает, пока открыто окно терминала.

---

## Как поднять бесплатный сервер на Oracle Cloud

1. Регистрация: [cloud.oracle.com](https://www.oracle.com/cloud/free/) → Start for free.
   Понадобится карта для верификации (списаний нет, обычно холдируют ~1 $ и возвращают).
   Регион выбирайте ближайший — например, Frankfurt или Amsterdam; **сменить его потом нельзя**.
2. В консоли: **Compute → Instances → Create instance**.
3. Настройки:
   * Image: **Ubuntu 24.04**;
   * Shape: **Change shape → Ampere → VM.Standard.A1.Flex**, поставить **1 OCPU / 6 GB**
     (в бесплатный лимит входит до 4 OCPU / 24 GB, но 1/6 хватает с запасом и
     такие инстансы чаще доступны);
   * SSH keys: **Generate a key pair for me** → скачать приватный ключ.
4. **Create**. Через минуту появится Public IP.
5. Подключаемся:

```bash
chmod 600 ~/Downloads/ssh-key-*.key
ssh -i ~/Downloads/ssh-key-*.key ubuntu@ВАШ_IP
```

6. Дальше — «Вариант А» из шага 3 (одна команда).

Открывать порты и настраивать firewall не нужно: бот работает на long polling,
то есть сам ходит к Telegram, входящие соединения ему не требуются.

Если Oracle пишет «Out of capacity» при создании ARM-инстанса — попробуйте
другой Availability Domain или повторите через несколько часов; это обычная
история с бесплатными ARM-машинами.

---

## Частые проблемы

| Симптом | Причина и лечение |
|---|---|
| `RuntimeError: BOT_TOKEN не задан` | нет `.env` или строка пустая: `cp .env.example .env && nano .env` |
| `Unauthorized` в логах | токен неверный или отозван — возьмите новый у BotFather |
| `permission denied while trying to connect to the Docker daemon` | добавьте себя в группу: `sudo usermod -aG docker $USER`, затем перелогиниться (или запускать через `sudo`) |
| Бот молчит на команды | он работает только в личке; проверьте `docker compose logs -f` |
| Не создаётся стикерпак | пользователь должен сначала написать боту `/start` в личку |
| Кончилось место на диске | `docker system prune -af` |
