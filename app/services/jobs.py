"""Хранилище активных задач: скачанный исходник живёт между нажатиями кнопок."""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from app.services.converter import SourceMedia

log = logging.getLogger(__name__)

JOB_TTL = 30 * 60          # полчаса на раздумья
CLEANUP_INTERVAL = 5 * 60


@dataclass(slots=True)
class Job:
    id: str
    user_id: int
    workdir: Path
    src_path: Path
    source: str                     # tiktok_cdn / tiktok_video / telegram / direct
    title: str = ""
    background: str = "white"       # фон для GIF/MP4
    start: float = 0.0              # с какой секунды брать видео
    fit_mode: str = "auto"          # auto | speed | trim
    emoji_list: list[str] = field(default_factory=lambda: ["🔥"])
    media: SourceMedia | None = None
    created_at: float = field(default_factory=time.time)

    def touch(self) -> None:
        self.created_at = time.time()

    def destroy(self) -> None:
        if self.media is not None:
            self.media.close()
            self.media = None
        shutil.rmtree(self.workdir, ignore_errors=True)


class JobStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._jobs: dict[str, Job] = {}
        self._task: asyncio.Task | None = None

    def create(self, user_id: int, src_path: Path, workdir: Path, source: str, title: str = "") -> Job:
        job_id = uuid.uuid4().hex[:12]
        job = Job(
            id=job_id,
            user_id=user_id,
            workdir=workdir,
            src_path=src_path,
            source=source,
            title=title,
        )
        self._jobs[job_id] = job
        return job

    def new_workdir(self) -> Path:
        path = self.root / uuid.uuid4().hex[:12]
        path.mkdir(parents=True, exist_ok=True)
        return path

    def get(self, job_id: str, user_id: int) -> Job | None:
        job = self._jobs.get(job_id)
        if job is None or job.user_id != user_id:
            return None
        job.touch()
        return job

    def drop(self, job_id: str) -> None:
        job = self._jobs.pop(job_id, None)
        if job:
            job.destroy()

    def start_cleanup(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._cleanup_loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None
        for job_id in list(self._jobs):
            self.drop(job_id)

    async def _cleanup_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(CLEANUP_INTERVAL)
                now = time.time()
                for job_id, job in list(self._jobs.items()):
                    if now - job.created_at > JOB_TTL:
                        log.debug("Удаляю просроченную задачу %s", job_id)
                        self.drop(job_id)
            except asyncio.CancelledError:  # pragma: no cover
                break
            except Exception as exc:  # pragma: no cover
                log.warning("Ошибка очистки задач: %s", exc)
