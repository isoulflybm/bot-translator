"""End-to-end pipeline: speech recognition -> translation -> voice synthesis."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from app.exceptions import (
    NoSpeechError,
    SameLanguageError,
    SpeechSynthesisError,
    TranslationError,
)
from app.languages import AUTO_CODE, Gender, get_language, language_for_whisper
from app.services.speech import SpeechRecognizer
from app.services.translate import GoogleTranslator
from app.services.tts import SpeechSynthesizer
from app.storage import UserSettings
from app.text_utils import normalize_text

logger = logging.getLogger(__name__)


class Stage(str, Enum):
    RECOGNIZING = "recognizing"
    TRANSLATING = "translating"
    SYNTHESIZING = "synthesizing"


@dataclass(frozen=True, slots=True)
class PipelineResult:
    recognized_text: str
    translated_text: str
    source_code: str
    target_code: str
    gender: Gender
    voice: str
    audio: bytes
    duration_seconds: float | None = None


StageCallback = Callable[[Stage], Awaitable[None]]


class VoiceTranslationPipeline:
    def __init__(
        self,
        *,
        recognizer: SpeechRecognizer,
        translator: GoogleTranslator,
        synthesizer: SpeechSynthesizer,
        max_concurrent_jobs: int = 1,
    ) -> None:
        self.recognizer = recognizer
        self.translator = translator
        self.synthesizer = synthesizer
        self._semaphore = asyncio.Semaphore(max(1, max_concurrent_jobs))

    async def process(
        self,
        audio_path: Path,
        settings: UserSettings,
        *,
        on_stage: StageCallback | None = None,
    ) -> PipelineResult:
        settings = settings.normalized()
        target_language = get_language(settings.target)
        if target_language is None:
            raise ValueError(f"Unsupported target language: {settings.target!r}")

        source_language = None
        if settings.source != AUTO_CODE:
            source_language = get_language(settings.source)
            if source_language is None:
                raise ValueError(f"Unsupported source language: {settings.source!r}")
            if source_language.code == target_language.code:
                raise SameLanguageError("", target_language)

        async with self._semaphore:
            await _notify(on_stage, Stage.RECOGNIZING)
            recognition = await asyncio.to_thread(
                self.recognizer.transcribe,
                audio_path,
                source_language.whisper_code if source_language else None,
            )
            recognized_text = normalize_text(recognition.text)
            if not recognized_text:
                raise NoSpeechError("Speech recognition returned no text")

            if source_language is not None:
                translation_source = source_language.translate_code
                source_code = source_language.code
            else:
                detected_language = language_for_whisper(recognition.language)
                if detected_language is not None and detected_language.code == target_language.code:
                    raise SameLanguageError(recognized_text, detected_language)
                translation_source = detected_language.translate_code if detected_language else "auto"
                source_code = detected_language.code if detected_language else recognition.language

            logger.info(
                "Processing voice: source=%s detected=%s target=%s chars=%d",
                settings.source,
                source_code,
                target_language.code,
                len(recognized_text),
            )

            await _notify(on_stage, Stage.TRANSLATING)
            translated_text = normalize_text(
                await self.translator.translate(
                    recognized_text,
                    translation_source,
                    target_language.translate_code,
                )
            )
            if not translated_text:
                raise TranslationError("Сервис перевода вернул пустой результат")

            await _notify(on_stage, Stage.SYNTHESIZING)
            voice_candidates = target_language.voice_candidates(settings.gender)
            synthesized = await self.synthesizer.synthesize(translated_text, voice_candidates)
            if not synthesized.data:
                raise SpeechSynthesisError("Сервис озвучки вернул пустой файл")
            voice = synthesized.voice or voice_candidates[0]

            return PipelineResult(
                recognized_text=recognized_text,
                translated_text=translated_text,
                source_code=source_code,
                target_code=target_language.code,
                gender=settings.gender,
                voice=voice,
                audio=synthesized.data,
                duration_seconds=synthesized.duration_seconds,
            )


async def _notify(callback: StageCallback | None, stage: Stage) -> None:
    if callback is not None:
        await callback(stage)
