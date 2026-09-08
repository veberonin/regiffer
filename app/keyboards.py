"""Клавиатуры бота."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

BG_LABELS = {"white": "⬜ белый", "black": "⬛ чёрный", "transparent": "🔲 прозрачный"}
BG_ORDER = ("white", "black", "transparent")


def next_background(current: str) -> str:
    idx = BG_ORDER.index(current) if current in BG_ORDER else 0
    return BG_ORDER[(idx + 1) % len(BG_ORDER)]


def choice_keyboard(job_id: str, *, animated: bool, background: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    sticker_label = "🧩 Стикер" if animated else "🧩 Стикер (статичный)"
    kb.row(
        InlineKeyboardButton(text=sticker_label, callback_data=f"job:{job_id}:sticker"),
        InlineKeyboardButton(text="🎞 GIF", callback_data=f"job:{job_id}:gif"),
    )
    kb.row(InlineKeyboardButton(text="📦 И то, и то", callback_data=f"job:{job_id}:both"))
    kb.row(
        InlineKeyboardButton(
            text=f"Фон GIF: {BG_LABELS[background]}", callback_data=f"job:{job_id}:bg"
        )
    )
    kb.row(InlineKeyboardButton(text="✖️ Отмена", callback_data=f"job:{job_id}:cancel"))
    return kb.as_markup()


def pack_keyboard(link: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="➕ Добавить пак себе", url=link))
    return kb.as_markup()
