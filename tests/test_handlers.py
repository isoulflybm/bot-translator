from __future__ import annotations

from typing import Any

import pytest
from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteMessage,
    EditMessageText,
    GetFile,
    SendMessage,
    SendVoice,
)

from app.exceptions import (
    NoSpeechError,
    SameLanguageError,
    SpeechSynthesisError,
    TranslationError,
)
from app.languages import Gender, get_language
from app.storage import UserSettings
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
)
from tests.conftest import AppContext
from tests.helpers import (
    FakeTelegramSession,
    button_texts,
    callback_data_list,
    callback_update,
    feed_update,
    make_result,
    message_update,
    voice_json,
)

MAIN_MENU_CALLBACKS = ["lang:src:0", "lang:tgt:0", "voice:female", "voice:male", "swap", "help"]


async def _feed(app: AppContext, update: dict[str, Any]) -> list[Any]:
    start = len(app.session.requests)
    await feed_update(app.bot, app.dispatcher, update)
    return app.session.requests[start:]


def _by_type(requests: list[Any], method_type: type[Any]) -> list[Any]:
    return [request for request in requests if isinstance(request, method_type)]


def _reply_target(method: Any) -> int | None:
    reply_parameters = getattr(method, "reply_parameters", None)
    if reply_parameters is not None:
        return reply_parameters.message_id
    return getattr(method, "reply_to_message_id", None)


async def test_start_shows_main_menu_with_defaults(app: AppContext) -> None:
    requests = await _feed(app, message_update(text="/start", message_id=10))

    assert len(requests) == 1
    send = requests[0]
    assert isinstance(send, SendMessage)
    assert send.chat_id == 101
    assert "Голосовой переводчик" in send.text
    assert "🇷🇺 Русский" in send.text
    assert "🇬🇧 Английский" in send.text
    assert "👩 Женский" in send.text
    assert callback_data_list(send.reply_markup) == MAIN_MENU_CALLBACKS
    assert "✅ 👩 Женский" in button_texts(send.reply_markup)


async def test_menu_and_settings_commands_are_aliases_of_start(app: AppContext) -> None:
    for command in ("/menu", "/settings"):
        requests = await _feed(app, message_update(text=command))
        assert len(requests) == 1
        assert isinstance(requests[0], SendMessage)
        assert "Голосовой переводчик" in requests[0].text
        assert callback_data_list(requests[0].reply_markup) == MAIN_MENU_CALLBACKS


async def test_help_command_and_help_callback(app: AppContext) -> None:
    requests = await _feed(app, message_update(text="/help"))
    assert len(requests) == 1
    help_send = requests[0]
    assert isinstance(help_send, SendMessage)
    assert "Как пользоваться ботом" in help_send.text
    assert "5 мин" in help_send.text
    assert callback_data_list(help_send.reply_markup) == ["menu"]

    requests = await _feed(app, callback_update("help"))
    assert isinstance(requests[0], AnswerCallbackQuery)
    edit = _by_type(requests, EditMessageText)[-1]
    assert "Как пользоваться ботом" in edit.text
    assert callback_data_list(edit.reply_markup) == ["menu"]

    requests = await _feed(app, callback_update("menu"))
    edit = _by_type(requests, EditMessageText)[-1]
    assert "Голосовой переводчик" in edit.text
    assert callback_data_list(edit.reply_markup) == MAIN_MENU_CALLBACKS


async def test_voice_gender_callback_updates_storage_and_menu(app: AppContext) -> None:
    requests = await _feed(app, callback_update("voice:male"))

    answers = _by_type(requests, AnswerCallbackQuery)
    assert len(answers) == 1
    assert answers[0].text == "Голос: 👨 Мужской"
    assert answers[0].show_alert is not True
    edits = _by_type(requests, EditMessageText)
    assert len(edits) == 1
    assert "👨 Мужской" in edits[0].text
    assert "✅ 👨 Мужской" in button_texts(edits[0].reply_markup)
    assert (await app.storage.get(101)).gender is Gender.MALE

    requests = await _feed(app, callback_update("voice:female"))
    assert (await app.storage.get(101)).gender is Gender.FEMALE
    assert "✅ 👩 Женский" in button_texts(_by_type(requests, EditMessageText)[-1].reply_markup)


async def test_invalid_voice_callback_is_rejected(app: AppContext) -> None:
    requests = await _feed(app, callback_update("voice:robot"))
    answers = _by_type(requests, AnswerCallbackQuery)
    assert len(answers) == 1
    assert answers[0].text == TEXT_STALE_BUTTON
    assert answers[0].show_alert is True
    assert _by_type(requests, EditMessageText) == []
    assert (await app.storage.get(101)) == UserSettings()


async def test_swap_languages_callback(app: AppContext) -> None:
    requests = await _feed(app, callback_update("swap"))

    assert (await app.storage.get(101)) == UserSettings(
        source="en", target="ru", gender=Gender.FEMALE
    )
    answers = _by_type(requests, AnswerCallbackQuery)
    assert answers[0].text == "Языки перевода поменяны местами"
    edit = _by_type(requests, EditMessageText)[-1]
    assert "С языка: 🇬🇧 Английский" in edit.text
    assert "На язык: 🇷🇺 Русский" in edit.text
    assert callback_data_list(edit.reply_markup) == MAIN_MENU_CALLBACKS


async def test_swap_is_not_available_when_source_is_auto(app: AppContext) -> None:
    await app.storage.save(101, UserSettings(source="auto", target="en", gender=Gender.MALE))

    requests = await _feed(app, callback_update("swap"))

    answers = _by_type(requests, AnswerCallbackQuery)
    assert len(answers) == 1
    assert answers[0].text == TEXT_SWAP_AUTO
    assert answers[0].show_alert is True
    assert _by_type(requests, EditMessageText) == []
    assert (await app.storage.get(101)) == UserSettings(
        source="auto", target="en", gender=Gender.MALE
    )


async def test_language_picker_pages(app: AppContext) -> None:
    requests = await _feed(app, callback_update("lang:src:0"))
    assert isinstance(requests[0], AnswerCallbackQuery)
    edit = _by_type(requests, EditMessageText)[-1]
    assert "Язык оригинала" in edit.text
    assert "🇷🇺 Русский" in edit.text
    data = callback_data_list(edit.reply_markup)
    assert "lang:src:set:auto" in data
    assert "lang:src:set:ru" in data
    assert "lang:src:1" in data
    assert "lang:src:-1" not in data
    assert data[-1] == "menu"
    assert "✅ 🇷🇺 Русский" in button_texts(edit.reply_markup)

    requests = await _feed(app, callback_update("lang:src:1"))
    edit = _by_type(requests, EditMessageText)[-1]
    data = callback_data_list(edit.reply_markup)
    assert "lang:src:0" in data
    assert "lang:src:2" in data
    assert "2/4" in button_texts(edit.reply_markup)

    requests = await _feed(app, callback_update("lang:tgt:0"))
    edit = _by_type(requests, EditMessageText)[-1]
    assert "Язык перевода" in edit.text
    assert "🇬🇧 Английский" in edit.text
    data = callback_data_list(edit.reply_markup)
    assert "lang:tgt:set:auto" not in data
    assert "lang:tgt:set:en" in data
    assert "✅ 🇬🇧 Английский" in button_texts(edit.reply_markup)


async def test_language_selection_and_auto_swap(app: AppContext) -> None:
    requests = await _feed(app, callback_update("lang:src:set:de"))
    assert isinstance(requests[0], AnswerCallbackQuery)
    assert requests[0].text == "Язык выбран"
    edit = _by_type(requests, EditMessageText)[-1]
    assert "С языка: 🇩🇪 Немецкий" in edit.text
    assert "На язык: 🇬🇧 Английский" in edit.text
    assert callback_data_list(edit.reply_markup) == MAIN_MENU_CALLBACKS
    assert (await app.storage.get(101)) == UserSettings(
        source="de", target="en", gender=Gender.FEMALE
    )

    # Choosing the current source as target swaps the direction automatically.
    requests = await _feed(app, callback_update("lang:tgt:set:de"))
    edit = _by_type(requests, EditMessageText)[-1]
    assert "С языка: 🇬🇧 Английский" in edit.text
    assert "На язык: 🇩🇪 Немецкий" in edit.text
    assert (await app.storage.get(101)) == UserSettings(
        source="en", target="de", gender=Gender.FEMALE
    )

    # Auto is available as a source.
    requests = await _feed(app, callback_update("lang:src:set:auto"))
    edit = _by_type(requests, EditMessageText)[-1]
    assert "С языка: 🌐 Определить автоматически" in edit.text
    assert (await app.storage.get(101)) == UserSettings(
        source="auto", target="de", gender=Gender.FEMALE
    )


@pytest.mark.parametrize(
    ("data", "expected_storage"),
    [
        ("lang:tgt:set:auto", UserSettings()),
        ("lang:src:set:xx", UserSettings()),
        ("lang:tgt:set:xx", UserSettings()),
        ("totally:unknown", UserSettings()),
    ],
)
async def test_invalid_callback_data_is_rejected(
    app: AppContext, data: str, expected_storage: UserSettings
) -> None:
    requests = await _feed(app, callback_update(data))

    answers = _by_type(requests, AnswerCallbackQuery)
    assert len(answers) == 1
    assert answers[0].text == TEXT_STALE_BUTTON
    assert answers[0].show_alert is True
    assert _by_type(requests, EditMessageText) == []
    assert (await app.storage.get(101)) == expected_storage


async def test_noop_callback_is_answered_silently(app: AppContext) -> None:
    requests = await _feed(app, callback_update("noop"))
    assert len(requests) == 1
    assert isinstance(requests[0], AnswerCallbackQuery)
    assert requests[0].text is None
    assert requests[0].show_alert is not True


async def test_callback_menu_edit_falls_back_to_new_message(app: AppContext) -> None:
    app.session.fail_next(EditMessageText, "Bad Request: message to edit not found")

    requests = await _feed(app, callback_update("voice:male"))

    answers = _by_type(requests, AnswerCallbackQuery)
    assert len(answers) == 1
    assert len(_by_type(requests, EditMessageText)) == 1
    sends = _by_type(requests, SendMessage)
    assert len(sends) == 1
    assert sends[0].chat_id == 101
    assert "Голосовой переводчик" in sends[0].text
    assert callback_data_list(sends[0].reply_markup) == MAIN_MENU_CALLBACKS


async def test_callback_menu_edit_not_modified_is_ignored(app: AppContext) -> None:
    app.session.fail_next(
        EditMessageText,
        "Bad Request: message is not modified: specified new message content is the same",
    )

    requests = await _feed(app, callback_update("voice:female"))

    assert len(_by_type(requests, AnswerCallbackQuery)) == 1
    assert len(_by_type(requests, EditMessageText)) == 1
    assert _by_type(requests, SendMessage) == []
    assert (await app.storage.get(101)).gender is Gender.FEMALE


async def test_group_chat_updates_are_ignored(app: AppContext) -> None:
    assert await _feed(app, message_update(text="/start", chat_type="group")) == []
    assert await _feed(app, message_update(voice=voice_json(), chat_type="group")) == []
    assert await _feed(app, callback_update("voice:male", chat_type="group")) == []
    assert (await app.storage.get(101)) == UserSettings()


async def test_non_voice_messages_get_helpful_replies(app: AppContext) -> None:
    cases = [
        (message_update(text="Привет"), TEXT_NEED_VOICE),
        (message_update(text="/unknown"), TEXT_UNKNOWN_COMMAND),
        (
            message_update(audio={"file_id": "a", "file_unique_id": "au", "duration": 3}),
            TEXT_NEED_VOICE_NOT_AUDIO,
        ),
        (
            message_update(
                photo=[{"file_id": "p", "file_unique_id": "pu", "width": 10, "height": 10}]
            ),
            TEXT_UNSUPPORTED_CONTENT,
        ),
    ]
    for update, expected in cases:
        requests = await _feed(app, update)
        assert len(requests) == 1
        send = requests[0]
        assert isinstance(send, SendMessage)
        assert send.text == expected
        assert send.parse_mode is None
        assert _reply_target(send) is None
        assert app.pipeline.calls == []


async def test_voice_happy_path(app: AppContext) -> None:
    requests = await _feed(
        app, message_update(voice=voice_json(duration=5, file_size=4096), message_id=77)
    )

    assert len(app.pipeline.calls) == 1
    call = app.pipeline.calls[0]
    assert call.settings == UserSettings(source="ru", target="en", gender=Gender.FEMALE)
    assert call.file_existed is True
    assert call.downloaded_bytes == app.session.download_bytes
    # The temporary voice file is removed after processing.
    assert not call.audio_path.exists()

    status_send = requests[0]
    assert isinstance(status_send, SendMessage)
    assert status_send.text == TEXT_STATUS_INITIAL
    assert status_send.parse_mode is None
    assert _reply_target(status_send) is None
    # Status message id returned by FakeTelegramSession.
    status_message_id = app.session.responses[app.session.requests.index(status_send)].message_id

    get_files = _by_type(requests, GetFile)
    assert len(get_files) == 1
    assert get_files[0].file_id == "voice-file-id"

    edits = _by_type(requests, EditMessageText)
    assert [edit.text for edit in edits] == [
        "🎧 Распознаю речь…",
        "🌐 Перевожу…",
        "🗣 Озвучиваю…",
        TEXT_STATUS_UPLOADING,
    ]
    assert all(edit.parse_mode is None for edit in edits)

    sends = _by_type(requests, SendVoice)
    assert len(sends) == 1
    send_voice = sends[0]
    assert send_voice.chat_id == 101
    assert send_voice.parse_mode is None
    assert send_voice.duration == 2
    assert _reply_target(send_voice) == 77
    assert send_voice.reply_parameters.allow_sending_without_reply is True
    assert send_voice.caption == (
        "🌐 🇷🇺 Русский → 🇬🇧 Английский\n"
        "🎧 Привет, как дела?\n"
        "💬 Hello, how are you?"
    )
    assert send_voice.voice.data == b"OggS-fake-result-voice"
    assert send_voice.voice.filename == "translation.ogg"

    deletes = _by_type(requests, DeleteMessage)
    assert len(deletes) == 1
    assert deletes[0].chat_id == 101
    assert deletes[0].message_id == status_message_id

    # Exact order of API calls.
    assert [type(request).__name__ for request in requests] == [
        "SendMessage",
        "GetFile",
        "EditMessageText",
        "EditMessageText",
        "EditMessageText",
        "EditMessageText",
        "SendVoice",
        "DeleteMessage",
    ]


async def test_voice_uses_saved_user_settings_and_pipeline_result(app: AppContext) -> None:
    await app.storage.save(
        202, UserSettings(source="auto", target="de", gender=Gender.MALE)
    )
    app.pipeline.result = make_result(
        recognized_text="Guten Morgen",
        translated_text="Доброе утро",
        source_code="de",
        target_code="ru",
        gender=Gender.MALE,
        voice="ru-RU-DmitryNeural",
        audio=b"custom-audio",
        duration_seconds=1.2,
    )

    requests = await _feed(
        app, message_update(user_id=202, voice=voice_json(), message_id=88)
    )

    assert len(app.pipeline.calls) == 1
    assert app.pipeline.calls[0].settings == UserSettings(
        source="auto", target="de", gender=Gender.MALE
    )
    send_voice = _by_type(requests, SendVoice)[0]
    assert send_voice.chat_id == 202
    assert send_voice.duration == 1
    assert send_voice.caption == (
        "🌐 🇩🇪 Немецкий → 🇷🇺 Русский\n"
        "🎧 Guten Morgen\n"
        "💬 Доброе утро"
    )
    assert send_voice.voice.data == b"custom-audio"


async def test_voice_without_duration_sends_voice_without_duration(app: AppContext) -> None:
    app.pipeline.result = make_result(duration_seconds=None)
    requests = await _feed(app, message_update(voice=voice_json()))
    send_voice = _by_type(requests, SendVoice)[0]
    assert send_voice.duration is None


@pytest.mark.parametrize(
    ("voice", "expected_parts"),
    [
        (
            voice_json(duration=301, file_size=4096),
            ["слишком длинное", "5 мин 1 с", "5 мин"],
        ),
        (
            voice_json(duration=5, file_size=20 * 1024 * 1024 + 1),
            ["слишком большое", "20 МБ"],
        ),
    ],
)
async def test_voice_limits_are_checked_before_processing(
    app: AppContext, voice: dict[str, Any], expected_parts: list[str]
) -> None:
    requests = await _feed(app, message_update(voice=voice))

    assert len(requests) == 1
    send = requests[0]
    assert isinstance(send, SendMessage)
    for part in expected_parts:
        assert part in send.text
    assert _by_type(requests, GetFile) == []
    assert _by_type(requests, SendVoice) == []
    assert app.pipeline.calls == []


@pytest.mark.parametrize(
    ("error", "expected_text"),
    [
        (NoSpeechError("empty"), TEXT_NO_SPEECH),
        (SameLanguageError("Привет, мир", get_language("ru")), "Речь уже на языке перевода — 🇷🇺 Русский"),
        (SameLanguageError("", get_language("ru")), TEXT_SAME_LANGUAGE_CONFIG),
        (TranslationError("down"), TEXT_TRANSLATION_FAILED),
        (SpeechSynthesisError("down"), TEXT_SYNTHESIS_FAILED),
    ],
)
async def test_voice_pipeline_errors_are_reported_in_status_message(
    app: AppContext, error: Exception, expected_text: str
) -> None:
    app.pipeline.error = error
    if isinstance(error, SameLanguageError):
        await app.storage.save(101, UserSettings(source="auto", target="ru", gender=Gender.FEMALE))

    requests = await _feed(app, message_update(voice=voice_json(), message_id=50))

    assert len(app.pipeline.calls) == 1
    assert _by_type(requests, SendVoice) == []
    assert _by_type(requests, DeleteMessage) == []
    edits = _by_type(requests, EditMessageText)
    final_edit = edits[-1]
    assert final_edit.parse_mode is None
    if isinstance(error, SameLanguageError) and error.recognized_text:
        assert "Речь уже на языке перевода — 🇷🇺 Русский" in final_edit.text
        assert "Привет, мир" in final_edit.text
        assert "/start" in final_edit.text
    else:
        assert final_edit.text == expected_text


async def test_voice_unexpected_error_is_reported_generically(app: AppContext) -> None:
    app.pipeline.error = RuntimeError("boom")

    requests = await _feed(app, message_update(voice=voice_json()))

    final_edit = _by_type(requests, EditMessageText)[-1]
    assert final_edit.text == TEXT_GENERIC_ERROR
    assert final_edit.parse_mode is None
    assert _by_type(requests, SendVoice) == []
    assert _by_type(requests, DeleteMessage) == []


async def test_voice_empty_download_is_reported(app: AppContext) -> None:
    app.session.download_bytes = b""

    requests = await _feed(app, message_update(voice=voice_json()))

    assert app.pipeline.calls == []
    final_edit = _by_type(requests, EditMessageText)[-1]
    assert final_edit.text == TEXT_DOWNLOAD_FAILED
    assert _by_type(requests, SendVoice) == []


async def test_voice_download_exception_is_reported(app: AppContext) -> None:
    app.session.fail_next(GetFile, RuntimeError("network is down"))

    requests = await _feed(app, message_update(voice=voice_json()))

    assert app.pipeline.calls == []
    final_edit = _by_type(requests, EditMessageText)[-1]
    assert final_edit.text == TEXT_DOWNLOAD_FAILED
    assert _by_type(requests, SendVoice) == []


async def test_voice_send_failure_with_reply_link_is_retried_without_reply(app: AppContext) -> None:
    app.session.fail_next(SendVoice, "Bad Request: message to be replied not found")

    requests = await _feed(app, message_update(voice=voice_json(), message_id=77))

    sends = _by_type(requests, SendVoice)
    assert len(sends) == 2
    assert _reply_target(sends[0]) == 77
    assert _reply_target(sends[1]) is None
    assert sends[1].voice.data == b"OggS-fake-result-voice"
    assert sends[1].voice.filename == "translation.ogg"
    assert len(_by_type(requests, DeleteMessage)) == 1
    # No error text after the successful retry: the last edit is the upload status.
    assert _by_type(requests, EditMessageText)[-1].text == TEXT_STATUS_UPLOADING


async def test_voice_send_failure_without_reply_error_is_reported(app: AppContext) -> None:
    app.session.fail_next(SendVoice, "Bad Request: voice messages are not allowed here")

    requests = await _feed(app, message_update(voice=voice_json()))

    assert len(_by_type(requests, SendVoice)) == 1
    final_edit = _by_type(requests, EditMessageText)[-1]
    assert final_edit.text == TEXT_SEND_FAILED
    assert final_edit.parse_mode is None
    assert _by_type(requests, DeleteMessage) == []


async def test_status_edit_failure_does_not_break_voice_delivery(app: AppContext) -> None:
    # Every status edit fails, but the voice must still be delivered.
    app.session.fail_next(EditMessageText, "Bad Request: message to edit not found")
    app.session.fail_next(EditMessageText, "Bad Request: message to edit not found")
    app.session.fail_next(EditMessageText, "Bad Request: message to edit not found")
    app.session.fail_next(EditMessageText, "Bad Request: message to edit not found")

    requests = await _feed(app, message_update(voice=voice_json()))

    assert len(_by_type(requests, SendVoice)) == 1
    assert len(_by_type(requests, DeleteMessage)) == 1


async def test_error_status_falls_back_to_reply_when_status_edit_fails(app: AppContext) -> None:
    app.pipeline.error = NoSpeechError("empty")
    # Status message was deleted by the user, so editing it fails.
    for _ in range(4):
        app.session.fail_next(EditMessageText, "Bad Request: message to edit not found")

    requests = await _feed(app, message_update(voice=voice_json(), message_id=55))

    sends = _by_type(requests, SendMessage)
    assert len(sends) == 2
    fallback = sends[-1]
    assert fallback.text == TEXT_NO_SPEECH
    assert fallback.parse_mode is None
    assert _reply_target(fallback) is None


def test_fake_session_type_annotation() -> None:
    # Guards against accidentally losing the helper class during refactoring.
    assert issubclass(FakeTelegramSession, object)
