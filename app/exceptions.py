"""Domain exceptions with clear meanings for the bot handlers."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.languages import Language


class TranslatorBotError(Exception):
    """Base class for expected processing errors."""


class NoSpeechError(TranslatorBotError):
    """Speech recognition returned no text."""


class SameLanguageError(TranslatorBotError):
    """The speech is already in the target language."""

    def __init__(self, recognized_text: str, language: Language) -> None:
        super().__init__(f"Speech is already in the target language: {language.code}")
        self.recognized_text = recognized_text
        self.language = language


class TranslationError(TranslatorBotError):
    """Text translation failed."""


class SpeechSynthesisError(TranslatorBotError):
    """Text-to-speech synthesis or audio conversion failed."""


class AudioConversionError(TranslatorBotError):
    """ffmpeg failed to convert synthesized audio."""
