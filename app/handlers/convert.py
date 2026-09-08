"""Приём исходников (ссылки и файлы) и выдача результата."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, FSInputFile, Message

from app.config import settings
from app.db import Database
from app.keyboards import BG_LABELS, choice_keyboard, next_background, pack_keyboard
from app.services import packs as packs_service
from app.services.converter import (
    ConversionError,
    build_gif_adaptive,
    build_mp4,
    build_static_sticker,
    build_video_sticker,
    load_source,
)
from app.services.fetcher import FetchError, extract_url, fetch_from_url
from app.services.jobs import Job, JobStore

log = logging.getLogger(__name__)
router = Router(name="convert")

EMOJI_RE = re.compile(
    "[" "\U0001F300-\U0001FAFF" "\U00002600-\U000027BF" "\U0001F000-\U0001F2FF" "\u2190-\u21FF" "]+"
)
OFFSET_RE = re.compile(r"(?:^|\s)@?(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:с|s|sec)?\s*$")

VIDEO_PREFETCH_SECONDS = 6.0        # сколько секунд видео тянем в память
MAX_TELEGRAM_UPLOAD_MB = 45


def human_size(num: int) -> str:
    return f"{num / 1024:.0f} KB" if num < 1024 * 1024 else f"{num / 1024 / 1024:.1f} MB"


def parse_extras(text: str) -> tuple[float, list[str]]:
    """Достаёт из подписи смещение по времени и эмодзи."""
    emojis = EMOJI_RE.findall(text or "")
    emoji_list = [ch for group in emojis for ch in group][:20]
    offset = 0.0
    if match := OFFSET_RE.search((text or "").replace("\n", " ").strip()):
        try:
            offset = float(match.group(1).replace(",", "."))
        except ValueError:
            offset = 0.0
    return offset, emoji_list


async def _emoji_for(db: Database, user_id: int, from_text: list[str]) -> list[str]:
    if from_text:
        return from_text
    saved = await db.get_default_emoji(user_id)
    return [saved or settings.default_emoji]


def describe(job: Job) -> str:
    media = job.media
    assert media is not None
    kind = "анимация" if media.is_animated else "картинка"
    lines = [
        f"✅ Готов исходник: <b>{kind}</b>, {media.width}×{media.height}",
    ]
    if media.is_animated:
        lines.append(f"⏱ {media.duration:.2f} с, {len(media.frames)} кадров")
    lines.append("🫥 прозрачный фон есть" if media.has_alpha else "🎨 фон непрозрачный")
    lines.append("")
    lines.append("Что делаем?")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Приём                                                                        #
# --------------------------------------------------------------------------- #


async def _start_job(
    message: Message,
    *,
    store: JobStore,
    db: Database,
    src_path: Path,
    workdir: Path,
    source: str,
    status: Message,
    offset: float,
    emoji_list: list[str],
    is_video_source: bool,
) -> None:
    job = store.create(message.from_user.id, src_path, workdir, source)
    job.start = offset
    job.emoji_list = emoji_list
    try:
        await status.edit_text("🧪 Разбираю кадры…")
        job.media = await load_source(
            src_path,
            start=offset,
            length=VIDEO_PREFETCH_SECONDS if is_video_source else None,
        )
    except ConversionError as exc:
        store.drop(job.id)
        await status.edit_text(f"❌ {exc}")
        return
    except Exception as exc:  # pragma: no cover
        log.exception("Ошибка разбора исходника")
        store.drop(job.id)
        await status.edit_text(f"❌ Не смог обработать файл: {exc}")
        return

    await status.edit_text(
        describe(job),
        reply_markup=choice_keyboard(
            job.id, animated=job.media.is_animated, background=job.background
        ),
    )


@router.message(F.text.regexp(r"https?://"))
async def handle_link(message: Message, store: JobStore, db: Database) -> None:
    url = extract_url(message.text or "")
    if not url:
        return
    offset, emoji_list = parse_extras((message.text or "").replace(url, " "))
    emoji_list = await _emoji_for(db, message.from_user.id, emoji_list)

    status = await message.answer("⏳ Качаю по ссылке…")
    workdir = store.new_workdir()
    try:
        fetched = await fetch_from_url(url, workdir)
    except FetchError as exc:
        await status.edit_text(f"❌ {exc}")
        return
    except Exception as exc:  # pragma: no cover
        log.exception("Не удалось скачать %s", url)
        await status.edit_text(f"❌ Ошибка загрузки: {exc}")
        return

    await _start_job(
        message,
        store=store,
        db=db,
        src_path=fetched.path,
        workdir=workdir,
        source=fetched.source,
        status=status,
        offset=offset,
        emoji_list=emoji_list,
        is_video_source=fetched.kind == "video",
    )


@router.message(F.photo | F.document | F.sticker | F.animation | F.video | F.video_note)
async def handle_file(message: Message, bot: Bot, store: JobStore, db: Database) -> None:
    file_id, filename, is_video = _extract_file(message)
    if file_id is None:
        await message.answer("Не понял, что это за файл. Пришлите картинку, гифку, видео или стикер.")
        return

    offset, emoji_list = parse_extras(message.caption or "")
    emoji_list = await _emoji_for(db, message.from_user.id, emoji_list)

    status = await message.answer("⏳ Забираю файл…")
    workdir = store.new_workdir()
    try:
        tg_file = await bot.get_file(file_id)
        if tg_file.file_size and tg_file.file_size > MAX_TELEGRAM_UPLOAD_MB * 1024 * 1024:
            await status.edit_text(f"❌ Файл больше {MAX_TELEGRAM_UPLOAD_MB} МБ — не берусь.")
            return
        suffix = Path(filename or tg_file.file_path or "input.bin").suffix or ".bin"
        dest = workdir / f"input{suffix}"
        await bot.download_file(tg_file.file_path, destination=dest)
    except Exception as exc:  # pragma: no cover
        log.exception("Не удалось скачать файл из Telegram")
        await status.edit_text(f"❌ Не смог забрать файл: {exc}")
        return

    await _start_job(
        message,
        store=store,
        db=db,
        src_path=dest,
        workdir=workdir,
        source="telegram",
        status=status,
        offset=offset,
        emoji_list=emoji_list,
        is_video_source=is_video,
    )


def _extract_file(message: Message) -> tuple[str | None, str | None, bool]:
    if message.photo:
        return message.photo[-1].file_id, "photo.jpg", False
    if message.sticker:
        st = message.sticker
        suffix = ".webm" if st.is_video else (".tgs" if st.is_animated else ".webp")
        return st.file_id, f"sticker{suffix}", st.is_video
    if message.animation:
        return message.animation.file_id, message.animation.file_name or "animation.mp4", True
    if message.video:
        return message.video.file_id, message.video.file_name or "video.mp4", True
    if message.video_note:
        return message.video_note.file_id, "note.mp4", True
    if message.document:
        return message.document.file_id, message.document.file_name or "file.bin", (
            (message.document.mime_type or "").startswith("video/")
        )
    return None, None, False


# --------------------------------------------------------------------------- #
# Кнопки                                                                       #
# --------------------------------------------------------------------------- #


@router.callback_query(F.data.startswith("job:"))
async def handle_choice(
    call: CallbackQuery, bot: Bot, store: JobStore, db: Database
) -> None:
    _, job_id, action = call.data.split(":", 2)
    job = store.get(job_id, call.from_user.id)
    if job is None or job.media is None:
        await call.answer("Задача устарела — пришлите ссылку заново.", show_alert=True)
        return

    if action == "cancel":
        store.drop(job_id)
        await call.message.edit_text("Отменил 👌")
        await call.answer()
        return

    if action == "bg":
        job.background = next_background(job.background)
        await call.message.edit_reply_markup(
            reply_markup=choice_keyboard(
                job.id, animated=job.media.is_animated, background=job.background
            )
        )
        await call.answer(f"Фон GIF: {BG_LABELS[job.background]}")
        return

    await call.answer()
    emoji_list = job.emoji_list or [settings.default_emoji]

    if action in ("sticker", "both"):
        await _make_sticker(call, bot, db, job, emoji_list)
    if action in ("gif", "both"):
        await _make_gif(call, job)

    if action in ("sticker", "gif", "both"):
        await call.message.edit_reply_markup(reply_markup=None)


async def _make_sticker(
    call: CallbackQuery, bot: Bot, db: Database, job: Job, emoji_list: list[str]
) -> None:
    media = job.media
    assert media is not None
    status = await call.message.answer("🎬 Собираю стикер…")
    try:
        if media.is_animated:
            out = job.workdir / "sticker.webm"
            result = await build_video_sticker(
                media, out, workdir=job.workdir, mode=job.fit_mode
            )
            fmt = "video"
        else:
            out = job.workdir / "sticker.webp"
            result = await build_static_sticker(media, out)
            fmt = "static"
    except ConversionError as exc:
        await status.edit_text(f"❌ {exc}")
        return
    except Exception as exc:  # pragma: no cover
        log.exception("Ошибка кодирования стикера")
        await status.edit_text(f"❌ Ошибка кодирования: {exc}")
        return

    display_name = call.from_user.first_name or call.from_user.username or "My"
    try:
        pack, created = await packs_service.add_sticker(
            bot,
            db,
            user_id=call.from_user.id,
            display_name=display_name,
            path=result.path,
            fmt=fmt,
            emoji_list=emoji_list,
        )
    except packs_service.PackError as exc:
        await status.edit_text(
            f"⚠️ Стикер готов, но в пак не попал: {exc}\nОтправляю файлом."
        )
        await call.message.answer_document(
            FSInputFile(result.path), caption="Готовый файл для @Stickers"
        )
        return

    await db.bump_counter(call.from_user.id, "made_stickers")

    tech = [f"{human_size(result.size)}"]
    if result.fps:
        tech.append(f"{result.fps} fps")
    if result.duration:
        tech.append(f"{result.duration:.2f} с")
    details = ", ".join(tech)
    note = f"\n<i>{result.note}</i>" if result.note else ""
    head = "🆕 Создал новый пак" if created else "➕ Добавил в пак"

    await status.edit_text(
        f"{head} <b>{pack.title}</b> ({pack.count}/{packs_service.MAX_STICKERS_PER_SET})\n"
        f"<code>{details}</code>{note}",
        reply_markup=pack_keyboard(pack.link),
    )
    try:
        remote = await bot.get_sticker_set(name=pack.name)
        if remote.stickers:
            await call.message.answer_sticker(remote.stickers[-1].file_id)
    except Exception:  # pragma: no cover
        pass


async def _make_gif(call: CallbackQuery, job: Job) -> None:
    media = job.media
    assert media is not None
    if not media.is_animated:
        await call.message.answer(
            "Это статичная картинка — гифку из неё делать нечего. Держите стикер 🙂"
        )
        return

    status = await call.message.answer("🎞 Собираю GIF…")
    try:
        gif_path = job.workdir / "result.gif"
        gif = await build_gif_adaptive(media, gif_path, bg=job.background)
        mp4_path = job.workdir / "result.mp4"
        mp4 = await build_mp4(media, mp4_path, bg=job.background, workdir=job.workdir)
    except ConversionError as exc:
        await status.edit_text(f"❌ {exc}")
        return
    except Exception as exc:  # pragma: no cover
        log.exception("Ошибка сборки GIF")
        await status.edit_text(f"❌ Не собрал GIF: {exc}")
        return

    note = f"\n<i>{gif.note}</i>" if gif.note else ""
    await status.edit_text(
        f"🎞 GIF готов: <code>{human_size(gif.size)}, {gif.fps} fps, "
        f"{gif.duration:.2f} с</code>{note}"
    )
    await call.message.answer_document(
        FSInputFile(gif_path, filename="regiffer.gif"),
        caption="Настоящий .gif — можно кидать куда угодно",
    )
    await call.message.answer_animation(
        FSInputFile(mp4_path, filename="regiffer.mp4"),
        caption=f"А это та же анимация как «гифка» в Telegram ({human_size(mp4.size)})",
    )
