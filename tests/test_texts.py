from __future__ import annotations

from app.exceptions import SameLanguageError
from app.languages import Gender, get_language
from app.storage import UserSettings
from app.text_utils import normalize_text, truncate_utf16, utf16_len
from app.texts import (
    CAPTION_BUDGET_UNITS,
    TEXT_SAME_LANGUAGE_CONFIG,
    build_result_caption,
    format_duration,
    format_help,
    format_language_picker,
    format_main_menu,
    format_same_language_error,
    format_voice_too_large,
    format_voice_too_long,
)
from tests.helpers import make_result


def test_format_duration() -> None:
    assert format_duration(0) == "0 с"
    assert format_duration(45) == "45 с"
    assert format_duration(60) == "1 мин"
    assert format_duration(300) == "5 мин"
    assert format_duration(301) == "5 мин 1 с"
    assert format_duration(3661) == "61 мин 1 с"


def test_main_menu_text() -> None:
    text = format_main_menu(UserSettings(source="ru", target="en", gender=Gender.FEMALE))
    assert "Голосовой переводчик" in text
    assert "🇷🇺 Русский" in text
    assert "🇬🇧 Английский" in text
    assert "👩 Женский" in text
    assert "голосовое сообщение" in text

    auto_text = format_main_menu(UserSettings(source="auto", target="de", gender=Gender.MALE))
    assert "Определить автоматически" in auto_text
    assert "🇩🇪 Немецкий" in auto_text
    assert "👨 Мужской" in auto_text


def test_language_picker_texts() -> None:
    settings = UserSettings(source="auto", target="ja")
    source_text = format_language_picker("src", settings)
    assert "Язык оригинала" in source_text
    assert "Определить автоматически" in source_text
    assert "Авто" in source_text

    target_text = format_language_picker("tgt", settings)
    assert "Язык перевода" in target_text
    assert "🇯🇵 Японский" in target_text


def test_help_text() -> None:
    text = format_help(300)
    assert "Как пользоваться ботом" in text
    assert "5 мин" in text
    assert "/start" in text
    assert "мужской или женский" in text


def test_voice_limit_texts() -> None:
    assert "5 мин 1 с" in format_voice_too_long(301, 300)
    assert "5 мин" in format_voice_too_long(301, 300)
    assert "20 МБ" in format_voice_too_large(20 * 1024 * 1024)
    assert "5 МБ" in format_voice_too_large(5 * 1024 * 1024)


def test_same_language_error_formatting() -> None:
    russian = get_language("ru")
    assert russian is not None
    error = SameLanguageError("Привет, как дела?", russian)
    text = format_same_language_error(error)
    assert "Речь уже на языке перевода — 🇷🇺 Русский" in text
    assert "Привет, как дела?" in text
    assert "/start" in text

    empty_error = SameLanguageError("", russian)
    assert format_same_language_error(empty_error) == TEXT_SAME_LANGUAGE_CONFIG

    long_error = SameLanguageError("а" * 5000, russian)
    long_text = format_same_language_error(long_error)
    assert len(long_text) < 1200
    assert "…" in long_text


def test_result_caption_short() -> None:
    result = make_result(
        recognized_text="Привет, как дела?",
        translated_text="Hello, how are you?",
    )
    caption = build_result_caption(result)
    assert caption == (
        "🌐 🇷🇺 Русский → 🇬🇧 Английский\n"
        "🎧 Привет, как дела?\n"
        "💬 Hello, how are you?"
    )
    assert utf16_len(caption) <= 1024


def test_result_caption_uses_unknown_detected_language_label() -> None:
    result = make_result(
        recognized_text="Прывітанне",
        translated_text="Hello",
        source_code="be",
        target_code="en",
    )
    caption = build_result_caption(result)
    assert caption.startswith("🌐 🌐 BE → 🇬🇧 Английский\n")


def test_result_caption_long_texts_fit_telegram_limit() -> None:
    for emoji in ("", "😀"):
        result = make_result(
            recognized_text=(f"Очень длинная фраза {emoji} " * 150),
            translated_text=(f"A very long sentence {emoji} " * 150),
        )
        caption = build_result_caption(result)
        assert utf16_len(caption) <= CAPTION_BUDGET_UNITS
        assert utf16_len(caption) <= 1024
        assert caption.startswith("🌐 🇷🇺 Русский → 🇬🇧 Английский\n")
        assert "\n🎧 " in caption
        assert "\n💬 " in caption
        assert caption.endswith("…")


def test_result_caption_prioritizes_translation_for_long_texts() -> None:
    result = make_result(
        recognized_text="Исходный текст. " * 300,
        translated_text="Translated text. " * 300,
    )
    caption = build_result_caption(result)
    _, source_part, translation_part = caption.split("\n")
    assert utf16_len(caption) <= CAPTION_BUDGET_UNITS
    assert translation_part.startswith("💬 Translated text.")
    assert utf16_len(translation_part) > utf16_len(source_part)


def test_result_caption_keeps_short_translation_when_source_is_huge() -> None:
    result = make_result(
        recognized_text="Очень длинный исходный текст. " * 300,
        translated_text="Short translation.",
    )
    caption = build_result_caption(result)
    assert "💬 Short translation." in caption
    assert utf16_len(caption) <= CAPTION_BUDGET_UNITS
    assert "…" in caption.split("\n")[1]


def test_result_caption_with_very_small_budget() -> None:
    result = make_result()
    caption = build_result_caption(result, budget_units=15)
    assert 0 < utf16_len(caption) <= 15


def test_truncate_utf16() -> None:
    assert truncate_utf16("abcdef", 10) == "abcdef"
    assert truncate_utf16("abcdef", 4) == "abc…"
    assert truncate_utf16("abcdef", 0) == ""
    assert truncate_utf16("abcdef", 1) == "…"
    assert truncate_utf16("😀😀😀", 5, ellipsis="…") == "😀😀…"
    assert utf16_len(truncate_utf16("😀" * 20, 21)) == 21
    # Truncation never splits a surrogate pair.
    truncated = truncate_utf16("a😀b", 2, ellipsis="!")
    assert truncated == "a!"


def test_normalize_text() -> None:
    assert normalize_text("  Привет,\n\n мир!  ") == "Привет, мир!"
    assert normalize_text(" \t ") == ""
