"""Юнит-тесты конвертера: гоняются на синтетических файлах, Telegram не нужен.

    pytest -q
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from app.services.converter import (
    STICKER_SIDE,
    STATIC_STICKER_MAX_BYTES,
    VIDEO_STICKER_MAX_BYTES,
    build_gif,
    build_static_sticker,
    build_video_sticker,
    fit_side,
    load_source,
    resample,
)


def _animation(path: Path, *, frames: int = 30, size: tuple[int, int] = (400, 400), duration: int = 60) -> Path:
    images = []
    for i in range(frames):
        img = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        x = 20 + i * 5
        draw.ellipse([x, 100, x + 150, 250], fill=(240, 40, 120, 255))
        images.append(img)
    images[0].save(
        path, format="WEBP", save_all=True, append_images=images[1:], duration=duration, loop=0
    )
    return path


@pytest.fixture()
def sample(tmp_path: Path) -> Path:
    return _animation(tmp_path / "sample.webp")


def test_fit_side_keeps_aspect_and_hits_512():
    img = Image.new("RGBA", (1000, 500))
    out = fit_side(img)
    assert out.size == (STICKER_SIDE, 256)

    tall = Image.new("RGBA", (300, 900))
    out = fit_side(tall)
    assert out.size == (171, STICKER_SIDE)


def test_load_animated_webp(sample: Path):
    media = asyncio.run(load_source(sample))
    assert media.is_animated
    assert len(media.frames) == 30
    assert media.has_alpha
    assert media.duration == pytest.approx(1.8, abs=0.05)


def test_resample_trims_long_animation(tmp_path: Path):
    long_anim = _animation(tmp_path / "long.webp", frames=60, duration=200)  # 12 секунд
    media = asyncio.run(load_source(long_anim))
    frames, duration, note = resample(media, 30)
    assert duration <= 3.01
    assert len(frames) == 90
    assert "обрезал" in note


def test_resample_speeds_up_slightly_long(tmp_path: Path):
    anim = _animation(tmp_path / "mid.webp", frames=40, duration=100)  # 4 секунды
    media = asyncio.run(load_source(anim))
    _, duration, note = resample(media, 30)
    assert duration <= 3.01
    assert "ускорил" in note


def test_video_sticker_fits_telegram_limits(sample: Path, tmp_path: Path):
    media = asyncio.run(load_source(sample))
    out = tmp_path / "sticker.webm"
    result = asyncio.run(build_video_sticker(media, out, workdir=tmp_path / "work"))
    assert out.exists()
    assert result.size <= VIDEO_STICKER_MAX_BYTES
    assert result.duration <= 3.01
    assert result.fps <= 30


def test_static_sticker_is_512(sample: Path, tmp_path: Path):
    media = asyncio.run(load_source(sample))
    out = tmp_path / "static.webp"
    result = asyncio.run(build_static_sticker(media, out))
    assert result.size <= STATIC_STICKER_MAX_BYTES
    with Image.open(out) as img:
        assert max(img.size) == STICKER_SIDE


def test_gif_backgrounds(sample: Path, tmp_path: Path):
    media = asyncio.run(load_source(sample))
    white = asyncio.run(build_gif(media, tmp_path / "w.gif", bg="white"))
    transparent = asyncio.run(build_gif(media, tmp_path / "t.gif", bg="transparent"))
    assert white.size > 0 and transparent.size > 0
    with Image.open(tmp_path / "t.gif") as img:
        assert "transparency" in img.info
