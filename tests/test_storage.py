from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.languages import Gender
from app.storage import Storage, UserSettings


async def test_storage_defaults(tmp_path: Path) -> None:
    storage = Storage(tmp_path / "nested" / "dir" / "bot.db")
    await storage.init()
    try:
        settings = await storage.get(123)
        assert settings == UserSettings(source="ru", target="en", gender=Gender.FEMALE)
    finally:
        await storage.close()


async def test_storage_roundtrip_and_user_isolation(tmp_path: Path) -> None:
    db_path = tmp_path / "bot.db"
    storage = Storage(db_path)
    await storage.init()
    try:
        await storage.save(1, UserSettings(source="auto", target="de", gender=Gender.MALE))
        await storage.save(2, UserSettings(source="uk", target="pl", gender=Gender.FEMALE))
        assert await storage.get(1) == UserSettings(source="auto", target="de", gender=Gender.MALE)
        assert await storage.get(2) == UserSettings(source="uk", target="pl", gender=Gender.FEMALE)

        await storage.save(1, UserSettings(source="en", target="ja", gender=Gender.FEMALE))
        assert await storage.get(1) == UserSettings(source="en", target="ja", gender=Gender.FEMALE)
        assert await storage.get(2) == UserSettings(source="uk", target="pl", gender=Gender.FEMALE)
        assert await storage.get(999) == UserSettings()
    finally:
        await storage.close()


async def test_storage_persists_after_reopen(tmp_path: Path) -> None:
    db_path = tmp_path / "bot.db"
    storage = Storage(db_path)
    await storage.init()
    await storage.save(7, UserSettings(source="auto", target="fr", gender=Gender.MALE))
    await storage.close()

    reopened = Storage(db_path)
    await reopened.init()
    try:
        assert await reopened.get(7) == UserSettings(source="auto", target="fr", gender=Gender.MALE)
    finally:
        await reopened.close()


async def test_storage_normalizes_bad_saved_values(tmp_path: Path) -> None:
    db_path = tmp_path / "bot.db"
    storage = Storage(db_path)
    await storage.init()
    try:
        with sqlite3.connect(db_path) as connection:
            connection.execute(
                "INSERT INTO user_settings (user_id, source, target, voice) VALUES (?, ?, ?, ?)",
                (1, "xx", "yy", "robot"),
            )
            connection.execute(
                "INSERT INTO user_settings (user_id, source, target, voice) VALUES (?, ?, ?, ?)",
                (2, "en", "en", "female"),
            )
            connection.execute(
                "INSERT INTO user_settings (user_id, source, target, voice) VALUES (?, ?, ?, ?)",
                (3, "auto", "de", "male"),
            )
            connection.commit()

        assert await storage.get(1) == UserSettings()
        assert await storage.get(2) == UserSettings()
        assert await storage.get(3) == UserSettings(source="auto", target="de", gender=Gender.MALE)
    finally:
        await storage.close()


@pytest.mark.parametrize(
    "bad_settings",
    [
        UserSettings(source="ru", target="ru", gender=Gender.FEMALE),
        UserSettings(source="xx", target="yy", gender="nope"),  # type: ignore[arg-type]
        UserSettings(source="auto", target="auto", gender=Gender.MALE),
    ],
)
async def test_save_normalizes_invalid_settings(tmp_path: Path, bad_settings: UserSettings) -> None:
    storage = Storage(tmp_path / "bot.db")
    await storage.init()
    try:
        await storage.save(5, bad_settings)
        loaded = await storage.get(5)
        assert loaded.source != loaded.target or loaded.source == "auto"
        assert loaded.target != "auto"
    finally:
        await storage.close()
