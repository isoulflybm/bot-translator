"""Telegram handlers: menu callbacks and voice message processing."""

from __future__ import annotations

import logging
import re
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InaccessibleMessage,
    InlineKeyboardMarkup,
    Message,
    ReplyParameters,
)

from app.config import Settings
from app.exceptions import (
    NoSpeechError,
    SameLanguageError,
    SpeechSynthesisError,
    TranslationError,
)
from app.keyboards import (
    back_to_menu_keyboard,
    language_picker_keyboard,
    main_menu_keyboard,
)
from app.languages import (
    AUTO_CODE,
    Gender,
    apply_language_choice,
    is_valid_source,
    is_valid_target,
)
from app.services.pipeline import PipelineResult, Stage, VoiceTranslationPipeline
from app.storage import Storage, UserSettings
from app.texts import (
    TEXT_DOWNLOAD_FAILED,
    TEXT_GENERIC_ERROR,
    TEXT_NEED_VOICE,
    TEXT_NEED_VOICE_NOT_AUDIO,
    TEXT_NO_SPEECH,
    TEXT_SAME_LANGUAGE_CONFIG,
    TEXT_SEND_FAILED,
    TEXT_STALE_BUTTON,
    TEXT_STATUS_INITIAL,
    TEXT_STATUS_UPLOADING,
    TEXT_SWAP_AUTO,
    TEXT_SYNTHESIS_FAILED,
    TEXT_TRANSLATION_FAILED,
    TEXT_UNKNOWN_COMMAND,
    TEXT_UNSUPPORTED_CONTENT,
    build_result_caption,
    format_help,
    format_language_picker,
    format_main_menu,
    format_same_language_error,
    format_voice_too_large,
    format_voice_too_long,
)

logger = logging.getLogger(__name__)

_STAGE_TEXTS = {
    Stage.RECOGNIZING: "🎧 Распознаю речь…",
    Stage.TRANSLATING: "🌐 Перевожу…",
    Stage.SYNTHESIZING: "🗣 Озвучиваю…",
}

_LANGUAGE_PAGE_RE = re.compile(r"^lang:(src|tgt):\d+$")
_LANGUAGE_SET_RE = re.compile(r"^lang:(src|tgt):set:(auto|[a-z]{2})$")

_MENU_EDIT_NOT_MODIFIED = "message is not modified"


def create_router(
    *,
    storage: Storage,
    pipeline: VoiceTranslationPipeline,
    settings: Settings,
) -> Router:
    router = Router(name="voice_translator")

    router.message.filter(F.chat.type == "private")
    router.callback_query.filter(_is_private_callback)

    # ------------------------------------------------------------------ commands
    @router.message(CommandStart())
    async def handle_start(message: Message) -> None:
        if message.from_user is None:
            return
        user_settings = await storage.get(message.from_user.id)
        await message.answer(
            format_main_menu(user_settings),
            reply_markup=main_menu_keyboard(user_settings),
        )

    @router.message(Command("menu", "settings"))
    async def handle_menu_command(message: Message) -> None:
        await handle_start(message)

    @router.message(Command("help"))
    async def handle_help_command(message: Message) -> None:
        await message.answer(
            format_help(settings.max_voice_seconds),
            reply_markup=back_to_menu_keyboard(),
        )

    # ------------------------------------------------------------------ callbacks
    @router.callback_query(F.data == "noop")
    async def handle_noop(callback: CallbackQuery) -> None:
        await callback.answer()

    @router.callback_query(F.data == "menu")
    async def handle_open_menu(callback: CallbackQuery) -> None:
        await callback.answer()
        user_settings = await storage.get(callback.from_user.id)
        await _edit_callback_message(
            callback,
            format_main_menu(user_settings),
            main_menu_keyboard(user_settings),
        )

    @router.callback_query(F.data == "help")
    async def handle_open_help(callback: CallbackQuery) -> None:
        await callback.answer()
        await _edit_callback_message(
            callback,
            format_help(settings.max_voice_seconds),
            back_to_menu_keyboard(),
        )

    @router.callback_query(F.data == "swap")
    async def handle_swap(callback: CallbackQuery) -> None:
        user_id = callback.from_user.id
        user_settings = await storage.get(user_id)
        if user_settings.source == AUTO_CODE:
            await callback.answer(TEXT_SWAP_AUTO, show_alert=True)
            return

        updated = UserSettings(
            source=user_settings.target,
            target=user_settings.source,
            gender=user_settings.gender,
        ).normalized()
        await storage.save(user_id, updated)
        await callback.answer("Языки перевода поменяны местами")
        await _edit_callback_message(
            callback,
            format_main_menu(updated),
            main_menu_keyboard(updated),
        )

    @router.callback_query(F.data.startswith("voice:"))
    async def handle_voice_choice(callback: CallbackQuery) -> None:
        raw_gender = callback.data.split(":", 1)[1] if callback.data else ""
        try:
            gender = Gender(raw_gender)
        except ValueError:
            await callback.answer(TEXT_STALE_BUTTON, show_alert=True)
            return

        user_id = callback.from_user.id
        user_settings = await storage.get(user_id)
        updated = replace(user_settings, gender=gender).normalized()
        await storage.save(user_id, updated)
        await callback.answer(f"Голос: {gender.title}")
        await _edit_callback_message(
            callback,
            format_main_menu(updated),
            main_menu_keyboard(updated),
        )

    @router.callback_query(F.data.regexp(_LANGUAGE_PAGE_RE))
    async def handle_language_page(callback: CallbackQuery) -> None:
        _, kind, page_text = (callback.data or "").split(":")
        user_id = callback.from_user.id
        user_settings = await storage.get(user_id)
        await callback.answer()
        await _edit_callback_message(
            callback,
            format_language_picker(kind, user_settings),
            language_picker_keyboard(kind, int(page_text), user_settings),
        )

    @router.callback_query(F.data.regexp(_LANGUAGE_SET_RE))
    async def handle_language_set(callback: CallbackQuery) -> None:
        _, kind, _, code = (callback.data or "").split(":")
        valid = is_valid_source(code) if kind == "src" else (code != AUTO_CODE and is_valid_target(code))
        if not valid:
            await callback.answer(TEXT_STALE_BUTTON, show_alert=True)
            return

        user_id = callback.from_user.id
        user_settings = await storage.get(user_id)
        new_source, new_target = apply_language_choice(
            user_settings.source, user_settings.target, kind, code
        )
        updated = UserSettings(
            source=new_source,
            target=new_target,
            gender=user_settings.gender,
        ).normalized()
        await storage.save(user_id, updated)
        await callback.answer("Язык выбран")
        await _edit_callback_message(
            callback,
            format_main_menu(updated),
            main_menu_keyboard(updated),
        )

    @router.callback_query()
    async def handle_unknown_callback(callback: CallbackQuery) -> None:
        await callback.answer(TEXT_STALE_BUTTON, show_alert=True)

    # ------------------------------------------------------------------ messages
    @router.message(F.voice)
    async def handle_voice_message(message: Message, bot: Bot) -> None:
        voice = message.voice
        if voice is None or message.from_user is None:
            return

        user_id = message.from_user.id
        user_settings = await storage.get(user_id)

        if voice.duration and voice.duration > settings.max_voice_seconds:
            await _reply_plain(
                message,
                format_voice_too_long(voice.duration, settings.max_voice_seconds),
            )
            return
        if voice.file_size and voice.file_size > settings.max_voice_bytes:
            await _reply_plain(message, format_voice_too_large(settings.max_voice_bytes))
            return
        if user_settings.source != AUTO_CODE and user_settings.source == user_settings.target:
            await _reply_plain(message, TEXT_SAME_LANGUAGE_CONFIG)
            return

        status_message = await message.answer(TEXT_STATUS_INITIAL, parse_mode=None)
        workdir = Path(tempfile.mkdtemp(prefix="voice_translate_"))
        input_path = workdir / "input.ogg"

        try:
            try:
                await bot.download(voice.file_id, destination=input_path, timeout=60)
            except Exception:
                logger.exception("Failed to download voice file for user %s", user_id)
                await _finish_with_error(status_message, message, TEXT_DOWNLOAD_FAILED)
                return

            if not input_path.exists() or input_path.stat().st_size == 0:
                logger.error("Downloaded voice file is empty for user %s", user_id)
                await _finish_with_error(status_message, message, TEXT_DOWNLOAD_FAILED)
                return

            async def on_stage(stage: Stage) -> None:
                await _edit_status(status_message, _STAGE_TEXTS[stage])

            try:
                result = await pipeline.process(input_path, user_settings, on_stage=on_stage)
            except NoSpeechError:
                await _finish_with_error(status_message, message, TEXT_NO_SPEECH)
                return
            except SameLanguageError as exc:
                await _finish_with_error(
                    status_message, message, format_same_language_error(exc)
                )
                return
            except TranslationError as exc:
                logger.warning("Translation failed for user %s: %s", user_id, exc)
                await _finish_with_error(status_message, message, TEXT_TRANSLATION_FAILED)
                return
            except SpeechSynthesisError as exc:
                logger.warning("Speech synthesis failed for user %s: %s", user_id, exc)
                await _finish_with_error(status_message, message, TEXT_SYNTHESIS_FAILED)
                return
            except Exception:
                logger.exception("Unexpected pipeline error for user %s", user_id)
                await _finish_with_error(status_message, message, TEXT_GENERIC_ERROR)
                return

            await _edit_status(status_message, TEXT_STATUS_UPLOADING)
            try:
                await _send_voice_result(message, result)
            except Exception:
                logger.exception("Failed to send voice result to user %s", user_id)
                await _finish_with_error(status_message, message, TEXT_SEND_FAILED)
                return

            await _delete_status(status_message)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    @router.message(F.audio)
    async def handle_audio_message(message: Message) -> None:
        await _reply_plain(message, TEXT_NEED_VOICE_NOT_AUDIO)

    @router.message()
    async def handle_other_message(message: Message) -> None:
        if message.text and message.text.startswith("/"):
            await _reply_plain(message, TEXT_UNKNOWN_COMMAND)
        elif message.text:
            await _reply_plain(message, TEXT_NEED_VOICE)
        else:
            await _reply_plain(message, TEXT_UNSUPPORTED_CONTENT)

    return router


def _is_private_callback(callback: CallbackQuery) -> bool:
    return callback.message is not None and callback.message.chat.type == "private"


async def _edit_callback_message(
    callback: CallbackQuery,
    text: str,
    reply_markup: InlineKeyboardMarkup,
) -> None:
    """Edit the menu message, tolerating old/unchanged/inaccessible messages."""
    message = callback.message
    if isinstance(message, Message):
        try:
            await message.edit_text(text, reply_markup=reply_markup)
            return
        except TelegramBadRequest as exc:
            if _MENU_EDIT_NOT_MODIFIED in str(exc).lower():
                return
            logger.debug("Could not edit menu message, sending a new one: %s", exc)
        except TelegramAPIError as exc:
            logger.warning("Could not edit menu message, sending a new one: %s", exc)

    chat_id = (
        message.chat.id
        if isinstance(message, (Message, InaccessibleMessage))
        else callback.from_user.id
    )
    await callback.bot.send_message(chat_id=chat_id, text=text, reply_markup=reply_markup)


async def _edit_status(status_message: Message, text: str) -> None:
    try:
        await status_message.edit_text(text, parse_mode=None)
    except TelegramBadRequest as exc:
        if _MENU_EDIT_NOT_MODIFIED not in str(exc).lower():
            logger.debug("Could not edit status message: %s", exc)
    except TelegramAPIError as exc:
        logger.debug("Could not edit status message: %s", exc)


async def _finish_with_error(status_message: Message, original: Message, text: str) -> None:
    try:
        await status_message.edit_text(text, parse_mode=None)
        return
    except TelegramBadRequest as exc:
        if _MENU_EDIT_NOT_MODIFIED in str(exc).lower():
            return
        logger.debug("Could not put error into status message: %s", exc)
    except TelegramAPIError as exc:
        logger.debug("Could not put error into status message: %s", exc)
    await _reply_plain(original, text)


async def _delete_status(status_message: Message) -> None:
    try:
        await status_message.delete()
    except TelegramAPIError as exc:
        logger.debug("Could not delete status message: %s", exc)


async def _reply_plain(message: Message, text: str) -> None:
    try:
        await message.answer(text, parse_mode=None)
    except TelegramAPIError as exc:
        logger.warning("Could not send reply: %s", exc)


async def _send_voice_result(message: Message, result: PipelineResult) -> None:
    duration: int | None = None
    if result.duration_seconds and result.duration_seconds > 0:
        duration = max(1, round(result.duration_seconds))

    common_kwargs = {
        "caption": build_result_caption(result),
        "parse_mode": None,
        "duration": duration,
    }

    def make_file() -> BufferedInputFile:
        return BufferedInputFile(result.audio, filename="translation.ogg")

    try:
        await message.answer_voice(
            voice=make_file(),
            reply_parameters=ReplyParameters(
                message_id=message.message_id,
                allow_sending_without_reply=True,
            ),
            **common_kwargs,
        )
    except TelegramBadRequest as exc:
        # If the original voice message was deleted concurrently, resend without a reply link.
        error_text = str(exc).lower()
        if "reply" not in error_text and "replied" not in error_text:
            raise
        await message.answer_voice(voice=make_file(), **common_kwargs)
