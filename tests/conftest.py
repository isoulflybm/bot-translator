from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import pytest_asyncio
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from app.config import Settings
from app.handlers import create_router
from app.storage import Storage
from tests.helpers import FakePipeline, FakeTelegramSession


@dataclass
class AppContext:
    settings: Settings
    storage: Storage
    pipeline: FakePipeline
    dispatcher: Dispatcher
    bot: Bot
    session: FakeTelegramSession


@pytest_asyncio.fixture
async def app(tmp_path: Path) -> AsyncIterator[AppContext]:
    settings = Settings(
        _env_file=None,
        bot_token="123456:TEST-TOKEN",
        db_path=tmp_path / "data" / "bot.db",
        max_voice_seconds=300,
        max_voice_bytes=20 * 1024 * 1024,
    )
    storage = Storage(settings.db_path)
    await storage.init()
    pipeline = FakePipeline()
    dispatcher = Dispatcher()
    dispatcher.include_router(create_router(storage=storage, pipeline=pipeline, settings=settings))
    session = FakeTelegramSession()
    bot = Bot(
        token=settings.bot_token.get_secret_value(),
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    context = AppContext(
        settings=settings,
        storage=storage,
        pipeline=pipeline,
        dispatcher=dispatcher,
        bot=bot,
        session=session,
    )
    yield context
    await storage.close()
    await session.close()
