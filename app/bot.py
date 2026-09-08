"""Точка входа: сборка бота и запуск long polling."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from app.config import settings
from app.db import Database
from app.handlers import common, convert
from app.services.ffmpeg_tools import ffmpeg_bin
from app.services.jobs import JobStore

log = logging.getLogger(__name__)

COMMANDS = [
    BotCommand(command="start", description="Как пользоваться"),
    BotCommand(command="packs", description="Мои стикерпаки"),
    BotCommand(command="newpack", description="Начать новый пак"),
    BotCommand(command="emoji", description="Эмодзи по умолчанию"),
    BotCommand(command="help", description="Помощь и лимиты"),
]


def setup_logging() -> None:
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)


async def run() -> None:
    setup_logging()
    settings.validate()
    log.info("ffmpeg: %s", ffmpeg_bin())

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    db = Database(settings.db_path)
    await db.connect()
    store = JobStore(settings.work_dir)
    store.start_cleanup()

    dp = Dispatcher()
    dp["db"] = db
    dp["store"] = store
    # Порядок важен: convert ловит ссылки и файлы, common — команды и всё остальное.
    dp.include_router(convert.router)
    dp.include_router(common.router)

    me = await bot.me()
    log.info("Запускаю @%s (id=%s)", me.username, me.id)
    await bot.set_my_commands(COMMANDS)

    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await store.stop()
        await db.close()
        await bot.session.close()


def main() -> None:
    try:
        asyncio.run(run())
    except (KeyboardInterrupt, SystemExit):
        log.info("Остановлено пользователем")


if __name__ == "__main__":
    main()
