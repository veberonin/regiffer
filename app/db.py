"""Небольшое хранилище на SQLite: какие паки принадлежат какому пользователю."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS packs (
    name        TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL,
    title       TEXT NOT NULL,
    idx         INTEGER NOT NULL DEFAULT 1,
    count       INTEGER NOT NULL DEFAULT 0,
    is_active   INTEGER NOT NULL DEFAULT 1,
    created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS packs_user_idx ON packs(user_id);

CREATE TABLE IF NOT EXISTS users (
    user_id       INTEGER PRIMARY KEY,
    default_emoji TEXT,
    made_stickers INTEGER NOT NULL DEFAULT 0,
    made_gifs     INTEGER NOT NULL DEFAULT 0,
    first_seen    INTEGER NOT NULL
);
"""


@dataclass(slots=True)
class Pack:
    name: str
    user_id: int
    title: str
    idx: int
    count: int
    is_active: bool

    @property
    def link(self) -> str:
        return f"https://t.me/addstickers/{self.name}"


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("База не инициализирована: вызовите connect().")
        return self._conn

    # --- пользователи ------------------------------------------------------
    async def touch_user(self, user_id: int) -> None:
        await self.conn.execute(
            "INSERT OR IGNORE INTO users(user_id, first_seen) VALUES (?, ?)",
            (user_id, int(time.time())),
        )
        await self.conn.commit()

    async def bump_counter(self, user_id: int, field: str) -> None:
        if field not in {"made_stickers", "made_gifs"}:
            raise ValueError(field)
        await self.touch_user(user_id)
        await self.conn.execute(
            f"UPDATE users SET {field} = {field} + 1 WHERE user_id = ?", (user_id,)
        )
        await self.conn.commit()

    async def get_default_emoji(self, user_id: int) -> str | None:
        async with self.conn.execute(
            "SELECT default_emoji FROM users WHERE user_id = ?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
        return row["default_emoji"] if row else None

    async def set_default_emoji(self, user_id: int, emoji: str) -> None:
        await self.touch_user(user_id)
        await self.conn.execute(
            "UPDATE users SET default_emoji = ? WHERE user_id = ?", (emoji, user_id)
        )
        await self.conn.commit()

    # --- паки --------------------------------------------------------------
    async def active_pack(self, user_id: int) -> Pack | None:
        async with self.conn.execute(
            "SELECT * FROM packs WHERE user_id = ? AND is_active = 1 ORDER BY idx DESC LIMIT 1",
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        return _to_pack(row) if row else None

    async def list_packs(self, user_id: int) -> list[Pack]:
        async with self.conn.execute(
            "SELECT * FROM packs WHERE user_id = ? ORDER BY idx", (user_id,)
        ) as cur:
            rows = await cur.fetchall()
        return [_to_pack(r) for r in rows]

    async def next_index(self, user_id: int) -> int:
        async with self.conn.execute(
            "SELECT COALESCE(MAX(idx), 0) AS m FROM packs WHERE user_id = ?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
        return int(row["m"]) + 1

    async def add_pack(self, pack: Pack) -> None:
        await self.conn.execute(
            "UPDATE packs SET is_active = 0 WHERE user_id = ?", (pack.user_id,)
        )
        await self.conn.execute(
            "INSERT OR REPLACE INTO packs(name, user_id, title, idx, count, is_active, created_at)"
            " VALUES (?, ?, ?, ?, ?, 1, ?)",
            (pack.name, pack.user_id, pack.title, pack.idx, pack.count, int(time.time())),
        )
        await self.conn.commit()

    async def increment_pack(self, name: str, delta: int = 1) -> None:
        await self.conn.execute(
            "UPDATE packs SET count = count + ? WHERE name = ?", (delta, name)
        )
        await self.conn.commit()

    async def set_pack_count(self, name: str, count: int) -> None:
        await self.conn.execute("UPDATE packs SET count = ? WHERE name = ?", (count, name))
        await self.conn.commit()

    async def deactivate_pack(self, name: str) -> None:
        await self.conn.execute("UPDATE packs SET is_active = 0 WHERE name = ?", (name,))
        await self.conn.commit()

    async def forget_pack(self, name: str) -> None:
        await self.conn.execute("DELETE FROM packs WHERE name = ?", (name,))
        await self.conn.commit()


def _to_pack(row: aiosqlite.Row) -> Pack:
    return Pack(
        name=row["name"],
        user_id=row["user_id"],
        title=row["title"],
        idx=row["idx"],
        count=row["count"],
        is_active=bool(row["is_active"]),
    )


db = Database(Path("data/regiffer.db"))
