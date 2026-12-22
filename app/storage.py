"""SQLite storage for per-user bot settings."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import aiosqlite

from app.languages import (
    AUTO_CODE,
    DEFAULT_GENDER,
    DEFAULT_SOURCE,
    DEFAULT_TARGET,
    Gender,
    is_valid_source,
    is_valid_target,
)


@dataclass(frozen=True, slots=True)
class UserSettings:
    source: str = DEFAULT_SOURCE
    target: str = DEFAULT_TARGET
    gender: Gender = DEFAULT_GENDER

    def normalized(self) -> UserSettings:
        """Return a valid settings object even if stored data is outdated."""
        source = self.source if is_valid_source(self.source) else DEFAULT_SOURCE
        target = self.target if is_valid_target(self.target) else DEFAULT_TARGET
        try:
            gender = Gender(self.gender)
        except ValueError:
            gender = DEFAULT_GENDER
        if source != AUTO_CODE and source == target:
            source, target = DEFAULT_SOURCE, DEFAULT_TARGET
        return UserSettings(source=source, target=target, gender=gender)


class Storage:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._db: aiosqlite.Connection | None = None

    async def init(self) -> None:
        if self._db is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = await aiosqlite.connect(self.path)
        db.row_factory = aiosqlite.Row
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id INTEGER PRIMARY KEY,
                source TEXT NOT NULL,
                target TEXT NOT NULL,
                voice TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        await db.commit()
        self._db = db

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None

    def _connection(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("Storage is not initialized; call init() first")
        return self._db

    async def get(self, user_id: int) -> UserSettings:
        db = self._connection()
        cursor = await db.execute(
            "SELECT source, target, voice FROM user_settings WHERE user_id = ?",
            (user_id,),
        )
        row = await cursor.fetchone()
        await cursor.close()
        if row is None:
            return UserSettings()
        return UserSettings(
            source=row["source"],
            target=row["target"],
            gender=row["voice"],  # type: ignore[arg-type]
        ).normalized()

    async def save(self, user_id: int, settings: UserSettings) -> None:
        settings = settings.normalized()
        db = self._connection()
        await db.execute(
            """
            INSERT INTO user_settings (user_id, source, target, voice, updated_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(user_id) DO UPDATE SET
                source = excluded.source,
                target = excluded.target,
                voice = excluded.voice,
                updated_at = CURRENT_TIMESTAMP
            """,
            (user_id, settings.source, settings.target, settings.gender.value),
        )
        await db.commit()
