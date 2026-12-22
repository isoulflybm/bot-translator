"""User-facing texts and caption formatting."""

from __future__ import annotations

from app.exceptions import SameLanguageError
from app.languages import language_label
from app.services.pipeline import PipelineResult
from app.storage import UserSettings
from app.text_utils import normalize_text, truncate_utf16, utf16_len

CAPTION_BUDGET_UNITS = 1000  # Telegram limit is 1024 UTF-16 code units; keep a margin.

TEXT_STATUS_INITIAL = "⏳ Обрабатываю голосовое сообщение…"
TEXT_STATUS_UPLOADING = "📤 Отправляю голосовое сообщение…"

TEXT_NEED_VOICE = (
    "🎙 Я понимаю только голосовые сообщения.\n"
    "Нажмите на значок микрофона, запишите фразу и отправьте её мне.\n"
    "Настройки — /start."
)
TEXT_NEED_VOICE_NOT_AUDIO = (
    "🎙 Пришлите, пожалуйста, именно голосовое сообщение "
    "(запишите его через микрофон в Telegram), а не аудиофайл."
)
TEXT_UNKNOWN_COMMAND = "🤔 Неизвестная команда. Откройте меню командой /start."
TEXT_UNSUPPORTED_CONTENT = (
    "🎙 Я работаю только с голосовыми сообщениями. Запишите фразу через микрофон и отправьте мне."
)
TEXT_STALE_BUTTON = "Кнопка устарела. Откройте меню командой /start."
TEXT_SWAP_AUTO = (
    "Сейчас язык оригинала определяется автоматически. "
    "Сначала выберите конкретный язык оригинала."
)

TEXT_NO_SPEECH = (
    "🤷 Не удалось распознать речь. Попробуйте записать голосовое ещё раз — "
    "ближе к микрофону и без лишнего шума."
)
TEXT_SAME_LANGUAGE_CONFIG = (
    "⚙️ Язык оригинала и язык перевода совпадают. Откройте /start и выберите разные языки."
)
TEXT_TRANSLATION_FAILED = (
    "😔 Не удалось перевести текст: сервис перевода временно недоступен. "
    "Попробуйте ещё раз через минуту."
)
TEXT_SYNTHESIS_FAILED = (
    "😔 Не удалось озвучить перевод: сервис озвучки временно недоступен. "
    "Попробуйте ещё раз через минуту."
)
TEXT_DOWNLOAD_FAILED = (
    "😔 Не удалось скачать голосовое сообщение. Попробуйте отправить его ещё раз."
)
TEXT_SEND_FAILED = (
    "😔 Не удалось отправить голосовое сообщение в Telegram. Попробуйте ещё раз."
)
TEXT_GENERIC_ERROR = (
    "😔 Что-то пошло не так при обработке голосового сообщения. Попробуйте ещё раз чуть позже."
)


def format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} с"
    minutes, remainder = divmod(seconds, 60)
    if remainder == 0:
        return f"{minutes} мин"
    return f"{minutes} мин {remainder} с"


def format_main_menu(settings: UserSettings) -> str:
    return (
        "🎙 <b>Голосовой переводчик</b>\n\n"
        "<b>Ваши настройки:</b>\n"
        f"• С языка: {language_label(settings.source)}\n"
        f"• На язык: {language_label(settings.target)}\n"
        f"• Голос: {settings.gender.title}\n\n"
        "Отправьте голосовое сообщение — я распознаю речь, переведу её "
        "и пришлю озвученный перевод."
    )


def format_language_picker(kind: str, settings: UserSettings) -> str:
    if kind == "src":
        current = language_label(settings.source)
        hint = (
            "\n\nЕсли выбрать «Авто», язык будет определяться по вашей речи. "
            "Для лучшей точности можно указать его вручную."
        )
        return (
            "🌐 <b>Язык оригинала</b>\n"
            f"Сейчас: {current}{hint}"
        )
    if kind == "tgt":
        current = language_label(settings.target)
        return (
            "🎯 <b>Язык перевода</b>\n"
            f"Сейчас: {current}\n\n"
            "Выберите язык, на который нужно переводить и озвучивать речь."
        )
    raise ValueError(f"Unknown language picker kind: {kind!r}")


def format_help(max_voice_seconds: int) -> str:
    limit = format_duration(max_voice_seconds)
    return (
        "ℹ️ <b>Как пользоваться ботом</b>\n\n"
        "1. В меню выберите язык оригинала и язык перевода.\n"
        "2. Выберите голос: мужской или женский.\n"
        "3. Отправьте голосовое сообщение.\n"
        "4. Бот распознает речь, переведёт её и пришлёт голосовое сообщение с переводом.\n\n"
        "<b>Подсказки:</b>\n"
        "• Язык оригинала можно определять автоматически.\n"
        "• Кнопка «Поменять языки» меняет направление перевода.\n"
        f"• Максимальная длительность голосового — {limit}.\n"
        "• Если речь уже на языке перевода, бот сообщит об этом и покажет распознанный текст.\n"
        "• Обработка идёт через интернет и занимает несколько секунд.\n\n"
        "Команды: /start — меню, /help — эта справка."
    )


def format_voice_too_long(duration_seconds: int, max_seconds: int) -> str:
    return (
        f"⏱ Голосовое сообщение слишком длинное: {format_duration(duration_seconds)}. "
        f"Максимальная длительность — {format_duration(max_seconds)}."
    )


def format_voice_too_large(max_bytes: int) -> str:
    max_mb = max_bytes / (1024 * 1024)
    size_text = f"{max_mb:.0f}" if max_mb >= 1 else f"{max_mb:.1f}"
    return (
        f"📦 Голосовое сообщение слишком большое. "
        f"Максимальный размер — {size_text} МБ."
    )


def format_same_language_error(error: SameLanguageError) -> str:
    if not error.recognized_text:
        return TEXT_SAME_LANGUAGE_CONFIG
    recognized = truncate_utf16(error.recognized_text, 900)
    return (
        f"🤷 Речь уже на языке перевода — {error.language.label}.\n\n"
        f"Распознанный текст:\n{recognized}\n\n"
        "Выберите другой язык перевода в меню /start."
    )


def build_result_caption(result: PipelineResult, budget_units: int = CAPTION_BUDGET_UNITS) -> str:
    """Build a plain-text caption with source and translated text within Telegram limits."""
    header = f"🌐 {language_label(result.source_code)} → {language_label(result.target_code)}"
    source = normalize_text(result.recognized_text)
    translated = normalize_text(result.translated_text)

    source_prefix = "🎧 "
    translation_prefix = "💬 "
    overhead = (
        utf16_len(header)
        + 1  # newline after header
        + utf16_len(source_prefix)
        + 1  # newline before translation
        + utf16_len(translation_prefix)
    )
    available = budget_units - overhead
    if available <= 0:
        return truncate_utf16(header, budget_units)

    source_units = utf16_len(source)
    translated_units = utf16_len(translated)

    if source_units + translated_units > available:
        # Reserve at least 60% for the translation, then give any unused space
        # back to the recognized source text.
        source_allowance = min(source_units, int(available * 0.4))
        translation_allowance = available - source_allowance
        translated = truncate_utf16(translated, translation_allowance)
        remaining = available - utf16_len(translated)
        source = truncate_utf16(source, remaining)

    return f"{header}\n{source_prefix}{source}\n{translation_prefix}{translated}"
