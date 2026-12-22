"""Entrypoint: wires services, bot and dispatcher together and starts polling."""

from __future__ import annotations

import asyncio
import logging
import shutil

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramNetworkError,
    TelegramUnauthorizedError,
)
from aiogram.types import BotCommand
from pydantic import ValidationError

from app.config import Settings
from app.handlers import create_router
from app.services.pipeline import VoiceTranslationPipeline
from app.services.speech import WhisperRecognizer
from app.services.translate import GoogleTranslator
from app.services.tts import EdgeTTSSynthesizer
from app.storage import Storage

logger = logging.getLogger(__name__)


def _load_settings() -> Settings:
    try:
        return Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        errors = exc.errors()
        token_missing = any(
            str(error.get("loc", ("",))[0]).lower() in {"bot_token", "telegram_bot_token"}
            for error in errors
        )
        if token_missing:
            print(
                "❌ Не задан токен бота (BOT_TOKEN).\n"
                "   Скопируйте .env.example в .env и укажите токен, полученный у @BotFather."
            )
        else:
            print(f"❌ Ошибка в настройках приложения:\n{exc}")
        raise SystemExit(1) from exc


def _configure_logging(settings: Settings) -> None:
    logging.basicConfig(
        level=getattr(logging, settings.log_level),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )
    # aiogram logs every polling iteration at DEBUG; keep it quieter.
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)


def _check_binaries(settings: Settings) -> None:
    for binary in (settings.ffmpeg_bin, settings.ffprobe_bin):
        if shutil.which(binary) is None:
            print(
                f"❌ Не найдена программа «{binary}».\n"
                "   Установите ffmpeg (Debian/Ubuntu: sudo apt install ffmpeg)."
            )
            raise SystemExit(1)


async def main() -> None:
    settings = _load_settings()
    _configure_logging(settings)
    _check_binaries(settings)

    # Connect to Telegram before loading the heavy local speech model, so that
    # a typo in BOT_TOKEN or a blocked network fails fast.
    bot = Bot(
        token=settings.bot_token.get_secret_value(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    try:
        await bot.delete_webhook()
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Открыть меню настроек"),
                BotCommand(command="help", description="Как пользоваться ботом"),
            ]
        )
    except TelegramUnauthorizedError:
        logger.error("Telegram отклонил токен бота")
        print("❌ Telegram отклонил BOT_TOKEN. Проверьте токен в файле .env.")
        await bot.session.close()
        raise SystemExit(1) from None
    except TelegramNetworkError as exc:
        logger.error("Нет связи с Telegram API: %s", exc)
        print("❌ Не удалось подключиться к Telegram. Проверьте доступ к api.telegram.org.")
        await bot.session.close()
        raise SystemExit(1) from None
    except TelegramAPIError as exc:
        logger.error("Ошибка Telegram API: %s", exc)
        print(f"❌ Ошибка Telegram API: {exc}")
        await bot.session.close()
        raise SystemExit(1) from None

    storage = Storage(settings.db_path)
    await storage.init()

    logger.info(
        "Загружаю модель распознавания речи «%s» (%s, %s). "
        "При первом запуске она скачивается в %s…",
        settings.whisper_model,
        settings.whisper_device,
        settings.whisper_compute_type,
        settings.whisper_download_root,
    )
    try:
        recognizer = await asyncio.to_thread(
            WhisperRecognizer,
            settings.whisper_model,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
            cpu_threads=settings.whisper_cpu_threads,
            beam_size=settings.whisper_beam_size,
            download_root=settings.whisper_download_root,
        )
    except Exception as exc:
        logger.exception("Не удалось загрузить модель Whisper")
        await storage.close()
        await bot.session.close()
        print(
            "❌ Не удалось загрузить модель распознавания речи.\n"
            "   Проверьте доступ в интернет и настройки WHISPER_MODEL / WHISPER_DEVICE / "
            "WHISPER_COMPUTE_TYPE.\n"
            f"   Подробности: {exc}"
        )
        raise SystemExit(1) from exc

    translator = GoogleTranslator(timeout=settings.translation_timeout_seconds)
    synthesizer = EdgeTTSSynthesizer(
        ffmpeg_bin=settings.ffmpeg_bin,
        ffprobe_bin=settings.ffprobe_bin,
        rate=settings.tts_rate,
        volume=settings.tts_volume,
        pitch=settings.tts_pitch,
        retries=settings.tts_retries,
        timeout=settings.tts_timeout_seconds,
    )
    pipeline = VoiceTranslationPipeline(
        recognizer=recognizer,
        translator=translator,
        synthesizer=synthesizer,
        max_concurrent_jobs=settings.max_concurrent_jobs,
    )

    dispatcher = Dispatcher()
    dispatcher.include_router(create_router(storage=storage, pipeline=pipeline, settings=settings))

    exit_code = 0
    try:
        logger.info("Бот запущен и ожидает сообщения. Для остановки нажмите Ctrl+C.")
        await dispatcher.start_polling(bot, close_bot_session=False)
    except TelegramUnauthorizedError:
        logger.error("Telegram отклонил токен бота")
        print("❌ Telegram отклонил BOT_TOKEN. Проверьте токен в файле .env.")
        exit_code = 1
    except TelegramNetworkError as exc:
        logger.error("Нет связи с Telegram API: %s", exc)
        print("❌ Не удалось подключиться к Telegram. Проверьте доступ к api.telegram.org.")
        exit_code = 1
    except TelegramAPIError as exc:
        logger.error("Ошибка Telegram API: %s", exc)
        print(f"❌ Ошибка Telegram API: {exc}")
        exit_code = 1
    finally:
        await translator.close()
        await storage.close()
        try:
            await bot.session.close()
        except Exception as exc:  # noqa: BLE001 - best-effort cleanup
            logger.debug("Не удалось закрыть сессию бота: %s", exc)

    if exit_code:
        raise SystemExit(exit_code)


if __name__ == "__main__":
    asyncio.run(main())
