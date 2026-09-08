"""Работа со стикерпаками: создание, добавление, авто-переезд в новый пак."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import FSInputFile, InputSticker

from app.db import Database, Pack

log = logging.getLogger(__name__)

MAX_STICKERS_PER_SET = 120          # лимит Telegram для обычных паков (Bot API 7.2+)
PACK_TITLE_LIMIT = 64
PACK_NAME_LIMIT = 64

_PACK_FULL_MARKERS = (
    "stickers_too_much",
    "stickerpack_stickers_too_much",
    "sticker set is full",
    "stickers too much",
)
_PACK_GONE_MARKERS = (
    "stickerset_invalid",
    "sticker set not found",
    "stickerset_not_modified",
)


class PackError(RuntimeError):
    """Ошибка работы со стикерпаком, текст показываем пользователю."""


def _clean_title(raw: str) -> str:
    title = re.sub(r"\s+", " ", raw).strip()
    return title[:PACK_TITLE_LIMIT] or "TikTok stickers"


def build_pack_name(user_id: int, idx: int, bot_username: str) -> str:
    name = f"tt{user_id}_{idx}_by_{bot_username}"
    if len(name) > PACK_NAME_LIMIT:  # pragma: no cover - на длинных юзернеймах
        name = f"t{user_id}_{idx}_by_{bot_username}"[:PACK_NAME_LIMIT]
    return name


def build_pack_title(display_name: str, idx: int) -> str:
    base = f"{display_name}: TikTok".strip()
    if idx > 1:
        base = f"{base} #{idx}"
    return _clean_title(base)


def _sticker(path: Path, fmt: str, emoji_list: list[str]) -> InputSticker:
    return InputSticker(
        sticker=FSInputFile(path),
        format=fmt,                 # "video" | "static" | "animated"
        emoji_list=emoji_list[:20] or ["🔥"],
    )


async def _create_pack(
    bot: Bot,
    db: Database,
    user_id: int,
    display_name: str,
    path: Path,
    fmt: str,
    emoji_list: list[str],
) -> Pack:
    me = await bot.me()
    idx = await db.next_index(user_id)

    for attempt in range(idx, idx + 20):
        name = build_pack_name(user_id, attempt, me.username or "bot")
        title = build_pack_title(display_name, attempt)
        try:
            await bot.create_new_sticker_set(
                user_id=user_id,
                name=name,
                title=title,
                stickers=[_sticker(path, fmt, emoji_list)],
            )
        except TelegramBadRequest as exc:
            message = str(exc).lower()
            if "occupied" in message or "invalid" in message and "name" in message:
                log.info("Имя пака %s занято, пробую следующее", name)
                continue
            if "user_is_bot" in message:
                raise PackError("Стикерпак нельзя создать для бота.") from exc
            if "peer_id_invalid" in message or "user not found" in message:
                raise PackError(
                    "Telegram не даёт создать пак: напишите боту /start в личку и повторите."
                ) from exc
            raise PackError(f"Telegram отказался создавать пак: {exc.message}") from exc

        pack = Pack(name=name, user_id=user_id, title=title, idx=attempt, count=1, is_active=True)
        await db.add_pack(pack)
        return pack

    raise PackError("Не удалось подобрать свободное имя для стикерпака.")


async def add_sticker(
    bot: Bot,
    db: Database,
    *,
    user_id: int,
    display_name: str,
    path: Path,
    fmt: str,
    emoji_list: list[str],
) -> tuple[Pack, bool]:
    """Добавляет стикер в активный пак пользователя.

    Возвращает (пак, был_ли_создан_новый_пак). Сам разруливает случаи
    «пак переполнен» и «пак удалён пользователем».
    """
    pack = await db.active_pack(user_id)

    if pack is None:
        created = await _create_pack(bot, db, user_id, display_name, path, fmt, emoji_list)
        return created, True

    if pack.count >= MAX_STICKERS_PER_SET:
        await db.deactivate_pack(pack.name)
        created = await _create_pack(bot, db, user_id, display_name, path, fmt, emoji_list)
        return created, True

    try:
        await bot.add_sticker_to_set(
            user_id=user_id, name=pack.name, sticker=_sticker(path, fmt, emoji_list)
        )
    except TelegramBadRequest as exc:
        message = str(exc).lower()
        if any(marker in message for marker in _PACK_FULL_MARKERS):
            await db.deactivate_pack(pack.name)
            created = await _create_pack(bot, db, user_id, display_name, path, fmt, emoji_list)
            return created, True
        if any(marker in message for marker in _PACK_GONE_MARKERS):
            log.info("Пак %s пропал, создаю новый", pack.name)
            await db.forget_pack(pack.name)
            created = await _create_pack(bot, db, user_id, display_name, path, fmt, emoji_list)
            return created, True
        raise PackError(f"Telegram не принял стикер: {exc.message}") from exc

    await db.increment_pack(pack.name)
    pack.count += 1
    return pack, False


async def sync_pack_count(bot: Bot, db: Database, pack: Pack) -> Pack:
    """Подтягивает реальное количество стикеров из Telegram."""
    try:
        remote = await bot.get_sticker_set(name=pack.name)
    except TelegramBadRequest:
        await db.forget_pack(pack.name)
        raise PackError("Пак больше не существует — он был удалён.")
    await db.set_pack_count(pack.name, len(remote.stickers))
    pack.count = len(remote.stickers)
    return pack


async def delete_last_sticker(bot: Bot, db: Database, pack: Pack) -> bool:
    """Удаляет последний стикер из пака (для кнопки «отменить»)."""
    try:
        remote = await bot.get_sticker_set(name=pack.name)
        if not remote.stickers:
            return False
        await bot.delete_sticker_from_set(sticker=remote.stickers[-1].file_id)
    except TelegramBadRequest as exc:
        log.warning("Не удалось удалить стикер: %s", exc)
        return False
    await db.set_pack_count(pack.name, max(0, pack.count - 1))
    return True
