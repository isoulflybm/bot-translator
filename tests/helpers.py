"""Test doubles for Telegram API and the processing pipeline."""

from __future__ import annotations

import asyncio
import itertools
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteMessage,
    DeleteWebhook,
    EditMessageText,
    GetFile,
    GetMe,
    SendMessage,
    SendVoice,
    SetMyCommands,
    TelegramMethod,
)
from aiogram.types import (
    Chat,
    File,
    InlineKeyboardMarkup,
    Message,
    Update,
    User,
    Voice,
)

from app.exceptions import (
    NoSpeechError,
    SameLanguageError,
    SpeechSynthesisError,
    TranslationError,
)
from app.languages import Gender
from app.services.pipeline import PipelineResult, Stage
from app.storage import UserSettings

_update_ids = itertools.count(1)


def private_chat(user_id: int = 101) -> dict[str, Any]:
    return {"id": user_id, "type": "private"}


def user_json(user_id: int = 101, *, is_bot: bool = False, first_name: str = "Тест") -> dict[str, Any]:
    return {"id": user_id, "is_bot": is_bot, "first_name": first_name}


def message_update(
    *,
    user_id: int = 101,
    chat_type: str = "private",
    message_id: int = 10,
    text: str | None = None,
    voice: dict[str, Any] | None = None,
    audio: dict[str, Any] | None = None,
    photo: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "message_id": message_id,
        "date": int(datetime.now(UTC).timestamp()),
        "chat": {"id": user_id, "type": chat_type},
        "from": user_json(user_id),
    }
    if text is not None:
        message["text"] = text
    if voice is not None:
        message["voice"] = voice
    if audio is not None:
        message["audio"] = audio
    if photo is not None:
        message["photo"] = photo
    return {"update_id": next(_update_ids), "message": message}


def voice_json(
    *,
    file_id: str = "voice-file-id",
    duration: int = 5,
    file_size: int = 4096,
) -> dict[str, Any]:
    return {
        "file_id": file_id,
        "file_unique_id": "voice-unique-id",
        "duration": duration,
        "mime_type": "audio/ogg",
        "file_size": file_size,
    }


def callback_update(
    data: str,
    *,
    user_id: int = 101,
    chat_type: str = "private",
    message_id: int = 20,
) -> dict[str, Any]:
    return {
        "update_id": next(_update_ids),
        "callback_query": {
            "id": f"cb-{next(_update_ids)}",
            "from": user_json(user_id),
            "chat_instance": "test-chat-instance",
            "data": data,
            "message": {
                "message_id": message_id,
                "date": int(datetime.now(UTC).timestamp()),
                "chat": {"id": user_id, "type": chat_type},
                "from": user_json(900, is_bot=True, first_name="TestBot"),
                "text": "Меню",
            },
        },
    }


def all_buttons(markup: InlineKeyboardMarkup | None) -> list[Any]:
    if markup is None:
        return []
    return [button for row in markup.inline_keyboard for button in row]


def callback_data_list(markup: InlineKeyboardMarkup | None) -> list[str]:
    return [button.callback_data for button in all_buttons(markup) if button.callback_data]


def button_texts(markup: InlineKeyboardMarkup | None) -> list[str]:
    return [button.text for button in all_buttons(markup)]


class FakeTelegramSession(BaseSession):
    """In-memory Telegram Bot API session that records requests and returns valid objects."""

    def __init__(self, download_bytes: bytes = b"OggS-fake-input-voice") -> None:
        super().__init__()
        self.requests: list[TelegramMethod[Any]] = []
        self.responses: list[Any] = []
        self.download_bytes = download_bytes
        self.failures: dict[type[TelegramMethod[Any]], list[Exception | str]] = {}
        self._message_id = 500
        self._me = User(id=900, is_bot=True, first_name="TestBot", username="test_bot")

    def fail_next(self, method_type: type[TelegramMethod[Any]], failure: Exception | str) -> None:
        self.failures.setdefault(method_type, []).append(failure)

    async def close(self) -> None:
        return None

    async def stream_content(
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: int = 30,
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ):
        yield self.download_bytes

    def _new_message(self, chat_id: int, text: str | None = None, voice: Voice | None = None) -> Message:
        self._message_id += 1
        return Message(
            message_id=self._message_id,
            date=datetime.now(UTC),
            chat=Chat(id=chat_id, type="private"),
            text=text,
            voice=voice,
        )

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,
    ) -> Any:
        self.requests.append(method)
        queue = self.failures.get(type(method))
        if queue:
            failure = queue.pop(0)
            self.responses.append(None)
            if isinstance(failure, str):
                raise TelegramBadRequest(method=method, message=failure)
            raise failure

        response = self._respond(method)
        if hasattr(response, "as_"):
            response = response.as_(bot)
        self.responses.append(response)
        return response

    def _respond(self, method: TelegramMethod[Any]) -> Any:
        if isinstance(method, SendMessage):
            return self._new_message(int(method.chat_id), text=method.text)
        if isinstance(method, EditMessageText):
            return self._new_message(int(method.chat_id or 101), text=method.text)
        if isinstance(method, SendVoice):
            voice = Voice(
                file_id="sent-voice",
                file_unique_id="sent-voice-unique",
                duration=method.duration or 1,
            )
            return self._new_message(int(method.chat_id), voice=voice)
        if isinstance(method, GetFile):
            return File(
                file_id=method.file_id,
                file_unique_id="file-unique-id",
                file_size=len(self.download_bytes),
                file_path="voice/input.ogg",
            )
        if isinstance(method, GetMe):
            return self._me
        if isinstance(method, (AnswerCallbackQuery, DeleteMessage, SetMyCommands, DeleteWebhook)):
            return True
        return True

    def find(self, method_type: type[TelegramMethod[Any]]) -> list[TelegramMethod[Any]]:
        return [request for request in self.requests if isinstance(request, method_type)]


@dataclass
class PipelineCall:
    audio_path: Path
    settings: UserSettings
    file_existed: bool
    downloaded_bytes: bytes | None


@dataclass
class FakePipeline:
    result: PipelineResult | None = None
    error: Exception | None = None
    delay: float = 0.0
    stages: tuple[Stage, ...] = (Stage.RECOGNIZING, Stage.TRANSLATING, Stage.SYNTHESIZING)
    calls: list[PipelineCall] = field(default_factory=list)
    active: int = 0
    max_active: int = 0

    async def process(
        self,
        audio_path: Path,
        settings: UserSettings,
        *,
        on_stage: Any = None,
    ) -> PipelineResult:
        path = Path(audio_path)
        data = path.read_bytes() if path.exists() else None
        self.calls.append(
            PipelineCall(
                audio_path=path,
                settings=settings,
                file_existed=path.exists(),
                downloaded_bytes=data,
            )
        )
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if on_stage is not None:
                for stage in self.stages:
                    await on_stage(stage)
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.error is not None:
                raise self.error
            if self.result is not None:
                return self.result
            target_voice = {
                "en": "en-US-AvaNeural",
                "ru": "ru-RU-SvetlanaNeural",
            }.get(settings.target, f"{settings.target}-voice")
            return PipelineResult(
                recognized_text="Привет, как дела?",
                translated_text="Hello, how are you?",
                source_code="ru" if settings.source == "auto" else settings.source,
                target_code=settings.target,
                gender=settings.gender,
                voice=target_voice,
                audio=b"OggS-fake-result-voice",
                duration_seconds=2.4,
            )
        finally:
            self.active -= 1


def make_result(
    *,
    recognized_text: str = "Привет, как дела?",
    translated_text: str = "Hello, how are you?",
    source_code: str = "ru",
    target_code: str = "en",
    gender: Gender = Gender.FEMALE,
    voice: str = "en-US-AvaNeural",
    audio: bytes = b"OggS-fake-result-voice",
    duration_seconds: float | None = 2.4,
) -> PipelineResult:
    return PipelineResult(
        recognized_text=recognized_text,
        translated_text=translated_text,
        source_code=source_code,
        target_code=target_code,
        gender=gender,
        voice=voice,
        audio=audio,
        duration_seconds=duration_seconds,
    )


async def feed_update(bot: Bot, dispatcher: Any, update_data: dict[str, Any]) -> Any:
    update = Update.model_validate(update_data, context={"bot": bot})
    return await dispatcher.feed_update(bot, update)


__all__ = [
    "FakePipeline",
    "FakeTelegramSession",
    "NoSpeechError",
    "PipelineCall",
    "SameLanguageError",
    "SpeechSynthesisError",
    "TranslationError",
    "all_buttons",
    "button_texts",
    "callback_data_list",
    "callback_update",
    "feed_update",
    "make_result",
    "message_update",
    "private_chat",
    "user_json",
    "voice_json",
]
