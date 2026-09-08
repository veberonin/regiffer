"""Ядро конвертации: исходник -> Telegram-стикер / GIF / MP4.

Ключевые технические моменты (проверены на практике):

* Анимированный WebP (формат стикеров TikTok, `.awebp`) большинство сборок
  ffmpeg (< 7.1) декодировать НЕ умеет — вытаскивается только первый кадр.
  Поэтому кадры мы разбираем через Pillow и отдаём ffmpeg PNG-последовательностью.
* Прозрачность в VP9 живёт только при `-pix_fmt yuva420p -auto-alt-ref 0`.
  Без второго флага альфа разваливается.
* Telegram жёстко режет видео-стикер по 256 KB, поэтому нужен подбор качества:
  бинарный поиск по CRF, а если не влезли — понижение FPS.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Literal, Sequence

from PIL import Image, ImageSequence

from app.services.ffmpeg_tools import FFmpegError, probe, run_ffmpeg

log = logging.getLogger(__name__)

# --- лимиты Telegram (core.telegram.org/stickers) ---------------------------
STICKER_SIDE = 512
EMOJI_SIDE = 100
VIDEO_STICKER_MAX_BYTES = 256 * 1024
STATIC_STICKER_MAX_BYTES = 512 * 1024
VIDEO_STICKER_MAX_DURATION = 3.0
VIDEO_STICKER_MAX_FPS = 30

FPS_LADDER = (30, 24, 20, 16, 12, 10)
CRF_MIN, CRF_MAX = 12, 63

IMAGE_SUFFIXES = {".webp", ".awebp", ".png", ".apng", ".gif", ".jpg", ".jpeg", ".bmp", ".tiff"}
VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv", ".m4v", ".avi", ".tgs"}

Background = Literal["transparent", "white", "black"]
BG_COLORS: dict[str, tuple[int, int, int, int]] = {
    "white": (255, 255, 255, 255),
    "black": (0, 0, 0, 255),
}


class ConversionError(RuntimeError):
    """Понятная пользователю ошибка конвертации."""


@dataclass(slots=True)
class SourceMedia:
    """Разобранный исходник: список RGBA-кадров + длительности кадров (сек)."""

    frames: list[Image.Image]
    durations: list[float]
    width: int
    height: int
    has_alpha: bool
    origin: str = "unknown"
    meta: dict = field(default_factory=dict)

    @property
    def is_animated(self) -> bool:
        return len(self.frames) > 1

    @property
    def duration(self) -> float:
        return sum(self.durations)

    def close(self) -> None:
        for frame in self.frames:
            try:
                frame.close()
            except Exception:  # pragma: no cover
                pass
        self.frames.clear()


@dataclass(slots=True)
class EncodeResult:
    path: Path
    size: int
    fps: int
    frames: int
    duration: float
    note: str = ""


# --------------------------------------------------------------------------- #
# Разбор исходника                                                             #
# --------------------------------------------------------------------------- #


def _frames_have_alpha(frames: Sequence[Image.Image]) -> bool:
    for frame in frames[: min(len(frames), 5)]:
        alpha = frame.getchannel("A")
        if alpha.getextrema()[0] < 250:
            return True
    return False


def _load_with_pillow(path: Path, *, max_frames: int = 600) -> SourceMedia | None:
    """Читает статичное изображение или анимацию (WebP / GIF / APNG)."""
    try:
        img = Image.open(path)
    except Exception:
        return None

    frames: list[Image.Image] = []
    durations: list[float] = []
    try:
        for frame in ImageSequence.Iterator(img):
            raw = frame.info.get("duration") or 0
            durations.append(max(float(raw), 20.0) / 1000.0)
            frames.append(frame.convert("RGBA").copy())
            if len(frames) >= max_frames:
                break
    except Exception as exc:
        log.warning("Pillow не смог разобрать %s: %s", path.name, exc)
        return None

    if not frames:
        return None
    if len(frames) == 1:
        durations = [0.0]

    return SourceMedia(
        frames=frames,
        durations=durations,
        width=frames[0].width,
        height=frames[0].height,
        has_alpha=_frames_have_alpha(frames),
        origin=(img.format or path.suffix.lstrip(".")).lower(),
    )


async def _load_with_ffmpeg(
    path: Path,
    *,
    start: float = 0.0,
    length: float | None = None,
    fps: int = VIDEO_STICKER_MAX_FPS,
) -> SourceMedia:
    """Достаёт кадры из видео (mp4/webm/mov) через ffmpeg."""
    info = await probe(path)
    tmp = Path(tempfile.mkdtemp(prefix="frames_"))
    try:
        args = ["-ss", f"{max(start, 0):.3f}"]
        if length:
            args += ["-t", f"{length:.3f}"]
        args += [
            "-i",
            str(path),
            "-vf",
            f"fps={fps}",
            "-vsync",
            "0",
            "-frames:v",
            "300",
            str(tmp / "%05d.png"),
        ]
        await run_ffmpeg(args)
        files = sorted(tmp.glob("*.png"))
        if not files:
            raise ConversionError("Из этого файла не удалось достать ни одного кадра.")
        frames = [Image.open(f).convert("RGBA") for f in files]
        for frame in frames:
            frame.load()
        return SourceMedia(
            frames=frames,
            durations=[1.0 / fps] * len(frames),
            width=frames[0].width,
            height=frames[0].height,
            has_alpha=_frames_have_alpha(frames),
            origin=info.get("codec") or "video",
            meta={"source_duration": info.get("duration")},
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


async def load_source(
    path: Path,
    *,
    start: float = 0.0,
    length: float | None = None,
) -> SourceMedia:
    """Универсальная загрузка: сначала пробуем Pillow, потом ffmpeg."""
    suffix = path.suffix.lower()
    if suffix not in VIDEO_SUFFIXES:
        media = await asyncio.to_thread(_load_with_pillow, path)
        if media is not None:
            return media
    try:
        return await _load_with_ffmpeg(path, start=start, length=length)
    except FFmpegError as exc:
        raise ConversionError(
            "Не получилось прочитать файл — похоже, это не картинка и не видео."
        ) from exc


# --------------------------------------------------------------------------- #
# Нормализация кадров                                                          #
# --------------------------------------------------------------------------- #


def fit_side(img: Image.Image, side: int = STICKER_SIDE) -> Image.Image:
    """Вписывает картинку так, чтобы большая сторона была ровно `side` px."""
    w, h = img.size
    if w >= h:
        nw, nh = side, max(1, round(h * side / w))
    else:
        nw, nh = max(1, round(w * side / h)), side
    if (nw, nh) == (w, h):
        return img
    return img.resize((nw, nh), Image.LANCZOS)


def _timeline(durations: Sequence[float]) -> list[float]:
    acc, starts = 0.0, []
    for d in durations:
        starts.append(acc)
        acc += d
    return starts


def resample(
    media: SourceMedia,
    fps: int,
    *,
    max_duration: float | None = VIDEO_STICKER_MAX_DURATION,
    mode: Literal["auto", "speed", "trim"] = "auto",
    start: float = 0.0,
) -> tuple[list[Image.Image], float, str]:
    """Приводит анимацию к постоянному FPS и укладывает в лимит длительности.

    Возвращает (кадры, итоговая длительность, пояснение для пользователя).
    """
    if not media.is_animated:
        return [media.frames[0]], 0.0, ""

    total = media.duration
    note = ""
    speed = 1.0
    window = total

    if max_duration and total > max_duration + 0.01:
        if mode == "trim" or (mode == "auto" and total > max_duration * 1.5):
            window = max_duration
            note = f"обрезал до {max_duration:g} с (Telegram не принимает длиннее)"
        else:
            speed = total / max_duration
            window = max_duration
            note = f"ускорил в {speed:.2f}× — исходник длиннее {max_duration:g} с"

    starts = _timeline(media.durations)
    count = max(1, int(round(window * fps)))
    out: list[Image.Image] = []
    for i in range(count):
        t = start + (i / fps) * speed
        idx = 0
        for j, s in enumerate(starts):
            if t + 1e-6 >= s:
                idx = j
            else:
                break
        out.append(media.frames[min(idx, len(media.frames) - 1)])
    return out, count / fps, note


def apply_background(frames: Iterable[Image.Image], bg: Background) -> list[Image.Image]:
    color = BG_COLORS.get(bg)
    if color is None:
        return list(frames)
    result = []
    for frame in frames:
        base = Image.new("RGBA", frame.size, color)
        base.alpha_composite(frame)
        result.append(base)
    return result


def _dump_pngs(frames: Sequence[Image.Image], target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for i, frame in enumerate(frames):
        frame.save(target / f"{i:05d}.png")


# --------------------------------------------------------------------------- #
# Кодирование                                                                  #
# --------------------------------------------------------------------------- #


async def _encode_vp9(
    png_dir: Path,
    out: Path,
    *,
    fps: int,
    crf: int,
    alpha: bool,
    cpu_used: int = 3,
) -> int:
    args = [
        "-framerate", str(fps),
        "-i", str(png_dir / "%05d.png"),
        "-c:v", "libvpx-vp9",
        "-pix_fmt", "yuva420p" if alpha else "yuv420p",
        "-auto-alt-ref", "0",     # обязателен, иначе ломается альфа
        "-lag-in-frames", "0",
        "-crf", str(crf),
        "-b:v", "0",
        "-cpu-used", str(cpu_used),
        "-row-mt", "1",
        "-an",
        "-loglevel", "error",
        str(out),
    ]
    await run_ffmpeg(args)
    return out.stat().st_size


async def build_video_sticker(
    media: SourceMedia,
    out_path: Path,
    *,
    workdir: Path | None = None,
    mode: Literal["auto", "speed", "trim"] = "auto",
    start: float = 0.0,
    side: int = STICKER_SIDE,
    max_bytes: int = VIDEO_STICKER_MAX_BYTES,
) -> EncodeResult:
    """Собирает WebM/VP9 стикер, гарантированно влезающий в лимит Telegram."""
    workdir = Path(workdir or tempfile.mkdtemp(prefix="vp9_"))
    workdir.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    alpha = media.has_alpha

    for attempt, fps in enumerate(FPS_LADDER):
        frames, duration, note = resample(media, fps, mode=mode, start=start)
        frames = [fit_side(f, side) for f in frames]
        png_dir = workdir / f"png_{fps}"
        await asyncio.to_thread(_dump_pngs, frames, png_dir)

        best: tuple[Path, int, int] | None = None
        lo, hi = CRF_MIN, CRF_MAX
        while lo <= hi:
            mid = (lo + hi) // 2
            candidate = workdir / f"try_{fps}_{mid}.webm"
            size = await _encode_vp9(png_dir, candidate, fps=fps, crf=mid, alpha=alpha)
            if size <= max_bytes:
                best = (candidate, size, mid)
                hi = mid - 1
            else:
                candidate.unlink(missing_ok=True)
                lo = mid + 1

        shutil.rmtree(png_dir, ignore_errors=True)
        if best:
            path, size, crf = best
            shutil.move(str(path), out_path)
            if note:
                notes.append(note)
            if attempt:
                notes.append(f"снизил до {fps} fps, чтобы влезть в 256 KB")
            if crf > 45:
                notes.append("качество пришлось прижать — исходник очень детальный")
            return EncodeResult(
                path=out_path,
                size=size,
                fps=fps,
                frames=len(frames),
                duration=duration,
                note="; ".join(notes),
            )

    raise ConversionError(
        "Не удалось ужать анимацию до 256 KB даже на 10 fps. "
        "Попробуйте более короткий фрагмент."
    )


async def build_static_sticker(
    media: SourceMedia,
    out_path: Path,
    *,
    side: int = STICKER_SIDE,
    max_bytes: int = STATIC_STICKER_MAX_BYTES,
) -> EncodeResult:
    """512px WebP для статичного стикера."""

    def _work() -> int:
        frame = fit_side(media.frames[0], side)
        for quality in (95, 90, 85, 75, 65, 50, 40):
            frame.save(out_path, format="WEBP", quality=quality, method=6)
            if out_path.stat().st_size <= max_bytes:
                return out_path.stat().st_size
        return out_path.stat().st_size

    size = await asyncio.to_thread(_work)
    if size > max_bytes:
        raise ConversionError("Картинка не ужимается в 512 KB.")
    return EncodeResult(path=out_path, size=size, fps=0, frames=1, duration=0.0)


GIF_TARGET_BYTES = 5 * 1024 * 1024      # чтобы не отправлять монстров на 30 МБ
GIF_LADDER = ((480, 20), (400, 18), (360, 15), (320, 12), (256, 10))


async def build_gif_adaptive(
    media: SourceMedia,
    out_path: Path,
    *,
    bg: Background = "white",
    max_duration: float | None = None,
    target_bytes: int = GIF_TARGET_BYTES,
) -> EncodeResult:
    """Делает GIF и, если он вышел слишком тяжёлым, ужимает размер и FPS."""
    last: EncodeResult | None = None
    for side, fps in GIF_LADDER:
        last = await build_gif(
            media, out_path, bg=bg, side=side, fps=fps, max_duration=max_duration
        )
        if last.size <= target_bytes:
            if (side, fps) != GIF_LADDER[0]:
                extra = f"ужал до {side}px / {fps} fps — иначе GIF весил бы слишком много"
                last.note = "; ".join(filter(None, [last.note, extra]))
            return last
    return last  # type: ignore[return-value]


async def build_gif(
    media: SourceMedia,
    out_path: Path,
    *,
    bg: Background = "white",
    side: int = 480,
    fps: int = 20,
    max_duration: float | None = None,
) -> EncodeResult:
    """GIF без ограничений Telegram: длительность исходника сохраняем.

    Прозрачность в GIF однобитная, поэтому по умолчанию подкладываем фон —
    так края остаются гладкими.
    """
    frames, duration, note = resample(media, fps, max_duration=max_duration)
    frames = [fit_side(f, side) for f in frames]
    frames = apply_background(frames, bg)

    def _work() -> int:
        delay = max(20, int(round(1000 / fps)))
        if bg == "transparent":
            prepared = [f.convert("RGBA") for f in frames]
            prepared[0].save(
                out_path,
                save_all=True,
                append_images=prepared[1:],
                duration=delay,
                loop=0,
                disposal=2,
                transparency=255,
                optimize=False,
            )
        else:
            prepared = [
                f.convert("RGB").convert("P", palette=Image.ADAPTIVE, colors=256) for f in frames
            ]
            prepared[0].save(
                out_path,
                save_all=True,
                append_images=prepared[1:],
                duration=delay,
                loop=0,
                optimize=True,
            )
        return out_path.stat().st_size

    size = await asyncio.to_thread(_work)
    if bg == "transparent":
        note = "; ".join(filter(None, [note, "прозрачный GIF: края могут быть с зубчиками"]))
    return EncodeResult(
        path=out_path, size=size, fps=fps, frames=len(frames), duration=duration, note=note
    )


async def build_mp4(
    media: SourceMedia,
    out_path: Path,
    *,
    bg: Background = "white",
    side: int = 512,
    fps: int = 30,
    workdir: Path | None = None,
    max_duration: float | None = None,
) -> EncodeResult:
    """MP4 (H.264) — то, что Telegram/Discord показывают как «гифку»."""
    workdir = Path(workdir or tempfile.mkdtemp(prefix="mp4_"))
    frames, duration, note = resample(media, fps, max_duration=max_duration)
    # H.264 требует чётные стороны
    frames = [fit_side(f, side) for f in frames]
    frames = apply_background(frames, "white" if bg == "transparent" else bg)
    w, h = frames[0].size
    frames = [f.resize((w - w % 2, h - h % 2), Image.LANCZOS) if (w % 2 or h % 2) else f for f in frames]

    png_dir = workdir / "png_mp4"
    await asyncio.to_thread(_dump_pngs, frames, png_dir)
    await run_ffmpeg(
        [
            "-framerate", str(fps),
            "-i", str(png_dir / "%05d.png"),
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-preset", "slow",
            "-crf", "23",
            "-movflags", "+faststart",
            "-an",
            "-loglevel", "error",
            str(out_path),
        ]
    )
    shutil.rmtree(png_dir, ignore_errors=True)
    return EncodeResult(
        path=out_path,
        size=out_path.stat().st_size,
        fps=fps,
        frames=len(frames),
        duration=duration,
        note=note,
    )
