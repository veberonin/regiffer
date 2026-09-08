"""Команды: /start, /help, /packs, /newpack, /emoji, /cancel."""

from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message

from app.config import settings
from app.db import Database
from app.keyboards import pack_keyboard
from app.services import packs as packs_service
from app.services.jobs import JobStore

log = logging.getLogger(__name__)
router = Router(name="common")

WELCOME = """👋 Я делаю из стикеров TikTok стикеры и гифки для Telegram.

<b>Как скормить мне стикер из TikTok</b>
1. Откройте TikTok в браузере на компьютере (Chrome или Edge), зайдите в переписку.
2. Перетащите стикер мышкой из чата на пустое место вкладки — откроется прямая ссылка на файл (заканчивается на <code>.awebp</code>).
3. Пришлите эту ссылку мне.

<b>Что ещё принимаю</b>
• ссылку на видео TikTok — вырежу первые 3 секунды;
• любой файл: webp, gif, mp4, webm, png, jpg;
• стикер из Telegram (перешлите его мне);
• фото или видео из галереи.

<b>Что отдаю</b>
• 🧩 стикер — сразу в ваш личный пак (ссылка t.me/addstickers/…);
• 🎞 GIF + mp4-версию для чатов.

<b>Полезные мелочи</b>
• Добавьте эмодзи в подпись — он станет эмодзи стикера.
• Число в конце сообщения = момент старта в видео: <code>ссылка 12.5</code>.
• /packs — ваши паки, /newpack — начать новый, /emoji 😎 — эмодзи по умолчанию.
"""

HELP_EXTRA = """<b>Технические лимиты Telegram</b> (я их соблюдаю автоматически)
• видео-стикер: WebM/VP9, сторона 512 px, до 3 секунд, до 30 fps, до 256 KB;
• статичный стикер: WebP, 512 px, до 512 KB;
• в паке до 120 стикеров — как заполнится, заведу следующий.

<b>Если ссылка не работает</b>
Ссылки TikTok подписаны и живут несколько часов (<code>x-expires</code> в URL).
Перетащите стикер заново — получите свежую ссылку.

<b>Прозрачность</b>
В стикере альфа сохраняется полностью. В GIF прозрачность однобитная, поэтому
по умолчанию подкладываю белый фон — переключается кнопкой перед конвертацией.
"""


@router.message(CommandStart())
async def cmd_start(message: Message, db: Database) -> None:
    await db.touch_user(message.from_user.id)
    await message.answer(WELCOME)


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(WELCOME + "\n" + HELP_EXTRA)


@router.message(Command("packs"))
async def cmd_packs(message: Message, bot: Bot, db: Database) -> None:
    user_packs = await db.list_packs(message.from_user.id)
    if not user_packs:
        await message.answer("У вас пока нет паков. Пришлите мне ссылку или файл — заведу.")
        return
    lines = ["<b>Ваши паки:</b>"]
    for pack in user_packs:
        mark = " ← активный" if pack.is_active else ""
        lines.append(
            f"• <a href=\"{pack.link}\">{pack.title}</a> — "
            f"{pack.count}/{packs_service.MAX_STICKERS_PER_SET}{mark}"
        )
    active = await db.active_pack(message.from_user.id)
    await message.answer(
        "\n".join(lines),
        reply_markup=pack_keyboard(active.link) if active else None,
        disable_web_page_preview=True,
    )


@router.message(Command("newpack"))
async def cmd_newpack(message: Message, db: Database) -> None:
    active = await db.active_pack(message.from_user.id)
    if active is None:
        await message.answer("Активного пака нет — следующий стикер и так создаст новый.")
        return
    await db.deactivate_pack(active.name)
    await message.answer(
        f"Ок, пак <b>{active.title}</b> закрыт. Следующий стикер уедет в новый пак."
    )


@router.message(Command("emoji"))
async def cmd_emoji(message: Message, command: CommandObject, db: Database) -> None:
    value = (command.args or "").strip()
    if not value:
        current = await db.get_default_emoji(message.from_user.id) or settings.default_emoji
        await message.answer(
            f"Сейчас эмодзи по умолчанию: {current}\nСменить: <code>/emoji 😎</code>"
        )
        return
    await db.set_default_emoji(message.from_user.id, value[:20])
    await message.answer(f"Готово, буду ставить {value[:20]}")


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, store: JobStore) -> None:
    await message.answer("Нечего отменять — просто пришлите новую ссылку или файл.")


@router.message(F.text)
async def fallback(message: Message) -> None:
    await message.answer(
        "Жду ссылку на стикер TikTok, ссылку на видео или файл 🙂\n"
        "Как достать ссылку на стикер — /help"
    )
