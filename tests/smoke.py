"""Локальная проверка конвейера без Telegram.

    python -m tests.smoke <файл или URL>

Без аргумента прогоняется синтетический анимированный WebP с альфой —
имитация стикера TikTok.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

from app.services.converter import (
    build_gif,
    build_mp4,
    build_static_sticker,
    build_video_sticker,
    load_source,
)
from app.services.fetcher import fetch_from_url


def make_sample(path: Path, frames: int = 40, size: int = 400) -> Path:
    images = []
    for i in range(frames):
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        x = 30 + int(i * (size - 220) / max(frames - 1, 1))
        draw.ellipse([x, 120, x + 180, 300], fill=(255, 60, 120, 255))
        draw.ellipse([x + 40, 160, x + 70, 190], fill=(255, 255, 255, 255))
        draw.text((40, 30), f"frame {i:02d}", fill=(255, 255, 255, 255))
        images.append(img)
    images[0].save(
        path, format="WEBP", save_all=True, append_images=images[1:], duration=60, loop=0, lossless=True
    )
    return path


async def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="smoke_"))
    arg = sys.argv[1] if len(sys.argv) > 1 else None

    if arg and arg.startswith("http"):
        print(f"→ качаю {arg[:80]}…")
        fetched = await fetch_from_url(arg, tmp)
        src = fetched.path
        print(f"  получен {src.name}, {src.stat().st_size / 1024:.0f} KB, источник {fetched.source}")
    elif arg:
        src = Path(arg)
    else:
        src = make_sample(tmp / "sample.webp")
        print(f"→ синтетический стикер: {src.stat().st_size / 1024:.0f} KB")

    media = await load_source(src, length=6.0)
    print(
        f"→ исходник: {media.width}×{media.height}, кадров {len(media.frames)}, "
        f"{media.duration:.2f} с, альфа={media.has_alpha}, формат={media.origin}"
    )

    if media.is_animated:
        result = await build_video_sticker(media, tmp / "sticker.webm", workdir=tmp)
        ok = result.size <= 256 * 1024
        print(
            f"→ стикер WebM/VP9: {result.size / 1024:.0f} KB, {result.fps} fps, "
            f"{result.duration:.2f} с, кадров {result.frames} "
            f"[{'OK' if ok else 'ПРЕВЫШЕН ЛИМИТ'}] {result.note}"
        )
        gif = await build_gif(media, tmp / "result.gif", bg="white")
        print(f"→ GIF (белый фон): {gif.size / 1024:.0f} KB, {gif.fps} fps, {gif.duration:.2f} с")
        gif_t = await build_gif(media, tmp / "result_t.gif", bg="transparent")
        print(f"→ GIF (прозрачный): {gif_t.size / 1024:.0f} KB")
        mp4 = await build_mp4(media, tmp / "result.mp4", bg="white", workdir=tmp)
        print(f"→ MP4: {mp4.size / 1024:.0f} KB")

    static = await build_static_sticker(media, tmp / "static.webp")
    print(f"→ статичный стикер: {static.size / 1024:.0f} KB")
    print(f"\nФайлы: {tmp}")


if __name__ == "__main__":
    asyncio.run(main())
