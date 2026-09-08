"""Конфигурация бота: читается из переменных окружения / .env."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent


def _get_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "да"}


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    try:
        return int(raw) if raw is not None else default
    except ValueError:
        return default


@dataclass(slots=True)
class Settings:
    bot_token: str = field(default_factory=lambda: os.getenv("BOT_TOKEN", "").strip())
    # Каталог для временных файлов конвертации
    work_dir: Path = field(
        default_factory=lambda: Path(os.getenv("WORK_DIR", "/tmp/regiffer")).resolve()
    )
    db_path: Path = field(
        default_factory=lambda: Path(os.getenv("DB_PATH", BASE_DIR / "data" / "regiffer.db")).resolve()
    )
    # Путь к ffmpeg. Пусто -> ищем системный, иначе бинарь из imageio-ffmpeg
    ffmpeg_path: str = field(default_factory=lambda: os.getenv("FFMPEG_PATH", "").strip())
    # Лимит на скачиваемый исходник (защита от гигабайтных видео)
    max_download_mb: int = field(default_factory=lambda: _get_int("MAX_DOWNLOAD_MB", 60))
    # Разрешить скачивание TikTok-видео по ссылке через yt-dlp
    enable_video_links: bool = field(default_factory=lambda: _get_bool("ENABLE_VIDEO_LINKS", True))
    # Эмодзи по умолчанию для новых стикеров
    default_emoji: str = field(default_factory=lambda: os.getenv("DEFAULT_EMOJI", "🔥"))
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO").upper())

    def validate(self) -> None:
        if not self.bot_token:
            raise RuntimeError(
                "BOT_TOKEN не задан. Скопируйте .env.example в .env и вставьте токен от @BotFather."
            )
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)


settings = Settings()
