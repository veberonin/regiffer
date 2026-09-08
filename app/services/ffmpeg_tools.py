"""Поиск и запуск ffmpeg.

Порядок поиска бинаря:
1. FFMPEG_PATH из окружения;
2. системный ffmpeg в PATH;
3. статический бинарь из пакета imageio-ffmpeg (ставится вместе с зависимостями),
   чтобы бот работал даже там, где ffmpeg не установлен в систему.
"""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
from functools import lru_cache
from pathlib import Path

from app.config import settings

log = logging.getLogger(__name__)

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)")
_STREAM_RE = re.compile(r"Stream #\d+:\d+.*?: Video: (\w+).*?, (\d+)x(\d+)")


class FFmpegError(RuntimeError):
    """ffmpeg завершился с ошибкой."""


@lru_cache(maxsize=1)
def ffmpeg_bin() -> str:
    if settings.ffmpeg_path:
        return settings.ffmpeg_path
    system = shutil.which("ffmpeg")
    if system:
        return system
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover - зависит от окружения
        raise FFmpegError(
            "ffmpeg не найден. Установите его в систему или добавьте пакет imageio-ffmpeg."
        ) from exc


async def run_ffmpeg(args: list[str], *, timeout: int = 180) -> str:
    """Запускает ffmpeg с указанными аргументами, возвращает stderr."""
    cmd = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", *args]
    log.debug("ffmpeg: %s", " ".join(cmd))
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError as exc:
        proc.kill()
        raise FFmpegError("ffmpeg не уложился в таймаут") from exc
    text = stderr.decode("utf-8", "replace")
    if proc.returncode != 0:
        raise FFmpegError(text.strip()[-1500:] or "неизвестная ошибка ffmpeg")
    return text


async def probe(path: Path) -> dict:
    """Мини-probe без ffprobe: парсим служебный вывод `ffmpeg -i`."""
    cmd = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-i", str(path)]
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
    )
    _, stderr = await proc.communicate()
    text = stderr.decode("utf-8", "replace")

    info: dict = {"duration": None, "codec": None, "width": None, "height": None, "has_audio": "Audio:" in text}
    if m := _DURATION_RE.search(text):
        h, mi, s = m.groups()
        info["duration"] = int(h) * 3600 + int(mi) * 60 + float(s)
    if m := _STREAM_RE.search(text):
        codec, w, h = m.groups()
        info["codec"] = codec
        info["width"] = int(w)
        info["height"] = int(h)
    return info
