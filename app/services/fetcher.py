"""Получение исходника: прямые ссылки на CDN TikTok, ссылки на видео, файлы."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx

from app.config import settings

log = logging.getLogger(__name__)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

URL_RE = re.compile(r"https?://\S+")
TIKTOK_VIDEO_HOSTS = {
    "tiktok.com", "www.tiktok.com", "m.tiktok.com",
    "vm.tiktok.com", "vt.tiktok.com", "lite.tiktok.com",
}
CDN_HINTS = ("tiktokcdn", "byteoversea", "ibyteimg", "tiktokv.com", "muscdn")
STICKER_HINTS = (".awebp", "video2sticker", "sticker", ".webp", ".gif", ".png", ".jpeg", ".jpg", ".mp4", ".webm")

SUFFIX_BY_CONTENT_TYPE = {
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "application/octet-stream": ".bin",
}


class FetchError(RuntimeError):
    """Ошибка получения исходника, текст показываем пользователю."""


@dataclass(slots=True)
class Fetched:
    path: Path
    kind: str          # "sticker_file" | "video" | "file"
    source: str        # "tiktok_cdn" | "tiktok_video" | "direct" | "telegram"
    title: str = ""


def extract_url(text: str) -> str | None:
    match = URL_RE.search(text or "")
    return match.group(0).rstrip(">)]},.;") if match else None


def classify_url(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    path_and_query = url.lower()
    if any(hint in host for hint in CDN_HINTS):
        return "tiktok_cdn"
    if host in TIKTOK_VIDEO_HOSTS or host.endswith(".tiktok.com"):
        return "tiktok_video"
    if any(hint in path_and_query for hint in STICKER_HINTS):
        return "direct"
    return "unknown"


def _guess_suffix(url: str, content_type: str | None) -> str:
    lowered = url.lower()
    if ".awebp" in lowered or ".webp" in lowered:
        return ".webp"
    for ext in (".gif", ".png", ".jpeg", ".jpg", ".mp4", ".webm"):
        if ext in lowered:
            return ".jpg" if ext == ".jpeg" else ext
    if content_type:
        return SUFFIX_BY_CONTENT_TYPE.get(content_type.split(";")[0].strip(), ".bin")
    return ".bin"


async def download_direct(url: str, dest_dir: Path) -> Fetched:
    """Качает файл по прямой ссылке (в т.ч. подписанный CDN-URL TikTok)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    limit = settings.max_download_mb * 1024 * 1024
    headers = {
        "User-Agent": UA,
        "Referer": "https://www.tiktok.com/",
        "Accept": "*/*",
    }
    try:
        async with httpx.AsyncClient(
            follow_redirects=True, timeout=httpx.Timeout(30.0), headers=headers
        ) as client:
            async with client.stream("GET", url) as response:
                if response.status_code in (403, 401):
                    raise FetchError(
                        "TikTok отклонил ссылку (403). Скорее всего, у неё истёк срок жизни: "
                        "в URL зашит параметр x-expires. Перетащите стикер из переписки заново "
                        "и пришлите свежую ссылку."
                    )
                if response.status_code == 404:
                    raise FetchError("По ссылке ничего нет (404). Проверьте, что скопировали её целиком.")
                if response.status_code >= 400:
                    raise FetchError(f"Сервер ответил ошибкой {response.status_code}.")

                suffix = _guess_suffix(url, response.headers.get("content-type"))
                path = dest_dir / f"{uuid.uuid4().hex}{suffix}"
                downloaded = 0
                with path.open("wb") as fh:
                    async for chunk in response.aiter_bytes(64 * 1024):
                        downloaded += len(chunk)
                        if downloaded > limit:
                            fh.close()
                            path.unlink(missing_ok=True)
                            raise FetchError(
                                f"Файл больше {settings.max_download_mb} МБ — не берусь."
                            )
                        fh.write(chunk)
    except httpx.HTTPError as exc:
        raise FetchError(f"Не смог скачать файл: {exc.__class__.__name__}.") from exc

    if path.stat().st_size == 0:
        path.unlink(missing_ok=True)
        raise FetchError("Скачался пустой файл.")

    kind = "video" if path.suffix in {".mp4", ".webm"} else "sticker_file"
    source = "tiktok_cdn" if classify_url(url) == "tiktok_cdn" else "direct"
    return Fetched(path=path, kind=kind, source=source)


async def download_tiktok_video(url: str, dest_dir: Path) -> Fetched:
    """Скачивает видео с TikTok через yt-dlp (без водяного знака, если доступно)."""
    if not settings.enable_video_links:
        raise FetchError("Обработка ссылок на видео отключена в настройках бота.")
    try:
        import yt_dlp  # noqa: F401
    except ImportError as exc:  # pragma: no cover
        raise FetchError("На сервере не установлен yt-dlp — ссылки на видео недоступны.") from exc

    dest_dir.mkdir(parents=True, exist_ok=True)
    out_tpl = str(dest_dir / f"{uuid.uuid4().hex}.%(ext)s")

    def _download() -> tuple[Path, str]:
        import yt_dlp

        options = {
            "outtmpl": out_tpl,
            "format": "mp4/bestvideo[ext=mp4]+bestaudio/best",
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "socket_timeout": 30,
            "http_headers": {"User-Agent": UA},
        }
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = Path(ydl.prepare_filename(info))
            if not filename.exists():
                candidates = list(dest_dir.glob(filename.stem + ".*"))
                if not candidates:
                    raise FetchError("yt-dlp не вернул файл.")
                filename = candidates[0]
            title = (info.get("title") or "").strip()[:60]
            return filename, title

    try:
        path, title = await asyncio.to_thread(_download)
    except FetchError:
        raise
    except Exception as exc:
        log.warning("yt-dlp упал на %s: %s", url, exc)
        raise FetchError(
            "Не смог скачать это видео. Бывает у приватных, региональных или "
            "удалённых роликов — попробуйте другую ссылку или пришлите файл."
        ) from exc

    limit = settings.max_download_mb * 1024 * 1024
    if path.stat().st_size > limit:
        path.unlink(missing_ok=True)
        raise FetchError(f"Видео больше {settings.max_download_mb} МБ — не берусь.")

    return Fetched(path=path, kind="video", source="tiktok_video", title=title)


async def fetch_from_url(url: str, dest_dir: Path) -> Fetched:
    kind = classify_url(url)
    if kind == "tiktok_video":
        return await download_tiktok_video(url, dest_dir)
    if kind in ("tiktok_cdn", "direct"):
        return await download_direct(url, dest_dir)
    # Неизвестная ссылка: пробуем как прямую, при неудаче — как видео
    try:
        return await download_direct(url, dest_dir)
    except FetchError:
        return await download_tiktok_video(url, dest_dir)


def cleanup(path: Path) -> None:
    try:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
    except Exception:  # pragma: no cover
        pass
