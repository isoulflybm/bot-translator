from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.exceptions import (
    NoSpeechError,
    SameLanguageError,
    SpeechSynthesisError,
    TranslationError,
)
from app.languages import Gender
from app.services.pipeline import PipelineResult, Stage, VoiceTranslationPipeline
from app.services.speech import RecognitionResult
from app.services.tts import SynthesizedAudio
from app.storage import UserSettings


class FakeRecognizer:
    def __init__(
        self,
        text: str = "  Привет,   как дела? ",
        language: str = "ru",
        error: Exception | None = None,
        delay: float = 0.0,
    ) -> None:
        self.text = text
        self.language = language
        self.error = error
        self.delay = delay
        self.calls: list[tuple[Path, str | None]] = []

    def transcribe(self, audio_path: Path, language: str | None = None) -> RecognitionResult:
        self.calls.append((Path(audio_path), language))
        if self.delay:
            import time

            time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return RecognitionResult(text=self.text, language=self.language)


class FakeTranslator:
    def __init__(
        self,
        result: str = "  Hello,   how are you? ",
        error: Exception | None = None,
        delay: float = 0.0,
    ) -> None:
        self.result = result
        self.error = error
        self.delay = delay
        self.calls: list[tuple[str, str, str]] = []
        self.active = 0
        self.max_active = 0

    async def translate(self, text: str, source: str, target: str) -> str:
        self.calls.append((text, source, target))
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.error is not None:
                raise self.error
            return self.result
        finally:
            self.active -= 1


class FakeSynthesizer:
    def __init__(
        self,
        audio: bytes = b"OggS-output-audio",
        duration: float | None = 2.5,
        error: Exception | None = None,
        used_voice: str | None = None,
    ) -> None:
        self.audio = audio
        self.duration = duration
        self.error = error
        self.used_voice = used_voice
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    async def synthesize(self, text: str, voices: str | tuple[str, ...]) -> SynthesizedAudio:
        candidates = (voices,) if isinstance(voices, str) else tuple(voices)
        self.calls.append((text, candidates))
        if self.error is not None:
            raise self.error
        return SynthesizedAudio(
            data=self.audio,
            duration_seconds=self.duration,
            voice=self.used_voice or candidates[0],
        )


def _pipeline(
    recognizer: FakeRecognizer | None = None,
    translator: FakeTranslator | None = None,
    synthesizer: FakeSynthesizer | None = None,
    *,
    max_concurrent_jobs: int = 1,
) -> tuple[VoiceTranslationPipeline, FakeRecognizer, FakeTranslator, FakeSynthesizer]:
    recognizer = recognizer or FakeRecognizer()
    translator = translator or FakeTranslator()
    synthesizer = synthesizer or FakeSynthesizer()
    pipeline = VoiceTranslationPipeline(
        recognizer=recognizer,  # type: ignore[arg-type]
        translator=translator,  # type: ignore[arg-type]
        synthesizer=synthesizer,  # type: ignore[arg-type]
        max_concurrent_jobs=max_concurrent_jobs,
    )
    return pipeline, recognizer, translator, synthesizer


async def test_explicit_languages_and_female_voice() -> None:
    pipeline, recognizer, translator, synthesizer = _pipeline()
    stages: list[Stage] = []

    async def on_stage(stage: Stage) -> None:
        stages.append(stage)

    result = await pipeline.process(
        Path("input.ogg"),
        UserSettings(source="ru", target="en", gender=Gender.FEMALE),
        on_stage=on_stage,
    )

    assert stages == [Stage.RECOGNIZING, Stage.TRANSLATING, Stage.SYNTHESIZING]
    assert recognizer.calls == [(Path("input.ogg"), "ru")]
    assert translator.calls == [("Привет, как дела?", "ru", "en")]
    assert synthesizer.calls == [
        (
            "Hello, how are you?",
            (
                "en-US-AvaNeural",
                "en-US-EmmaNeural",
                "en-US-JennyNeural",
                "en-US-AvaMultilingualNeural",
                "en-US-EmmaMultilingualNeural",
            ),
        )
    ]
    assert result == PipelineResult(
        recognized_text="Привет, как дела?",
        translated_text="Hello, how are you?",
        source_code="ru",
        target_code="en",
        gender=Gender.FEMALE,
        voice="en-US-AvaNeural",
        audio=b"OggS-output-audio",
        duration_seconds=2.5,
    )


async def test_auto_source_uses_detected_language_and_male_voice() -> None:
    recognizer = FakeRecognizer(text=" Hello there ", language="en")
    translator = FakeTranslator(result=" Привет ")
    synthesizer = FakeSynthesizer()
    pipeline, _, _, _ = _pipeline(recognizer, translator, synthesizer)

    result = await pipeline.process(
        Path("input.ogg"),
        UserSettings(source="auto", target="ru", gender=Gender.MALE),
    )

    assert recognizer.calls == [(Path("input.ogg"), None)]
    assert translator.calls == [("Hello there", "en", "ru")]
    assert synthesizer.calls == [
        (
            "Привет",
            (
                "ru-RU-DmitryNeural",
                "en-US-AndrewMultilingualNeural",
                "en-US-BrianMultilingualNeural",
            ),
        )
    ]
    assert result.source_code == "en"
    assert result.target_code == "ru"
    assert result.voice == "ru-RU-DmitryNeural"
    assert result.gender is Gender.MALE


async def test_auto_source_detected_as_target_raises_same_language_error() -> None:
    recognizer = FakeRecognizer(text="Привет, мир", language="ru")
    translator = FakeTranslator()
    synthesizer = FakeSynthesizer()
    pipeline, _, _, _ = _pipeline(recognizer, translator, synthesizer)
    stages: list[Stage] = []

    async def on_stage(stage: Stage) -> None:
        stages.append(stage)

    with pytest.raises(SameLanguageError) as exc_info:
        await pipeline.process(
            Path("input.ogg"),
            UserSettings(source="auto", target="ru", gender=Gender.FEMALE),
            on_stage=on_stage,
        )

    error = exc_info.value
    assert error.recognized_text == "Привет, мир"
    assert error.language.code == "ru"
    assert translator.calls == []
    assert synthesizer.calls == []
    assert stages == [Stage.RECOGNIZING]


async def test_auto_source_unknown_language_falls_back_to_auto_translate() -> None:
    recognizer = FakeRecognizer(text="Прывітанне, свет", language="be")
    translator = FakeTranslator(result="Hello, world")
    pipeline, _, _, _ = _pipeline(recognizer, translator)

    result = await pipeline.process(
        Path("input.ogg"),
        UserSettings(source="auto", target="en", gender=Gender.FEMALE),
    )

    assert translator.calls == [("Прывітанне, свет", "auto", "en")]
    assert result.source_code == "be"
    assert result.target_code == "en"


async def test_chinese_target_uses_zh_cn_translation_code_and_voice() -> None:
    recognizer = FakeRecognizer(text="Hello", language="en")
    translator = FakeTranslator(result="你好")
    synthesizer = FakeSynthesizer()
    pipeline, _, _, _ = _pipeline(recognizer, translator, synthesizer)

    result = await pipeline.process(
        Path("input.ogg"),
        UserSettings(source="auto", target="zh", gender=Gender.MALE),
    )

    assert translator.calls == [("Hello", "en", "zh-CN")]
    assert synthesizer.calls == [
        (
            "你好",
            (
                "zh-CN-YunxiNeural",
                "zh-CN-YunyangNeural",
                "en-US-AndrewMultilingualNeural",
                "en-US-BrianMultilingualNeural",
            ),
        )
    ]
    assert result.voice == "zh-CN-YunxiNeural"


async def test_pipeline_records_fallback_voice_used_by_synthesizer() -> None:
    synthesizer = FakeSynthesizer(used_voice="en-US-AvaMultilingualNeural")
    pipeline, _, _, _ = _pipeline(synthesizer=synthesizer)

    result = await pipeline.process(
        Path("input.ogg"),
        UserSettings(source="ru", target="en", gender=Gender.FEMALE),
    )

    assert result.voice == "en-US-AvaMultilingualNeural"
    assert result.gender is Gender.FEMALE
    assert synthesizer.calls[0][1][0] == "en-US-AvaNeural"


async def test_no_speech_raises_no_speech_error() -> None:
    recognizer = FakeRecognizer(text="   \n  ", language="ru")
    translator = FakeTranslator()
    pipeline, _, _, _ = _pipeline(recognizer, translator)

    with pytest.raises(NoSpeechError):
        await pipeline.process(
            Path("input.ogg"),
            UserSettings(source="ru", target="en", gender=Gender.FEMALE),
        )
    assert translator.calls == []


async def test_recognition_error_propagates() -> None:
    recognizer = FakeRecognizer(error=NoSpeechError("empty"))
    pipeline, _, _, _ = _pipeline(recognizer)

    with pytest.raises(NoSpeechError):
        await pipeline.process(Path("input.ogg"), UserSettings(source="ru", target="en"))


async def test_translation_error_propagates() -> None:
    translator = FakeTranslator(error=TranslationError("down"))
    synthesizer = FakeSynthesizer()
    pipeline, _, _, _ = _pipeline(translator=translator, synthesizer=synthesizer)

    with pytest.raises(TranslationError):
        await pipeline.process(Path("input.ogg"), UserSettings(source="ru", target="en"))
    assert synthesizer.calls == []


async def test_empty_translation_raises_translation_error() -> None:
    translator = FakeTranslator(result="   ")
    synthesizer = FakeSynthesizer()
    pipeline, _, _, _ = _pipeline(translator=translator, synthesizer=synthesizer)

    with pytest.raises(TranslationError):
        await pipeline.process(Path("input.ogg"), UserSettings(source="ru", target="en"))
    assert synthesizer.calls == []


async def test_empty_synthesized_audio_raises_speech_synthesis_error() -> None:
    synthesizer = FakeSynthesizer(audio=b"")
    pipeline, _, _, _ = _pipeline(synthesizer=synthesizer)

    with pytest.raises(SpeechSynthesisError):
        await pipeline.process(Path("input.ogg"), UserSettings(source="ru", target="en"))


async def test_unexpected_synthesizer_error_propagates() -> None:
    synthesizer = FakeSynthesizer(error=SpeechSynthesisError("tts down"))
    pipeline, _, _, _ = _pipeline(synthesizer=synthesizer)

    with pytest.raises(SpeechSynthesisError):
        await pipeline.process(Path("input.ogg"), UserSettings(source="ru", target="en"))


async def test_invalid_settings_are_normalized_before_processing() -> None:
    recognizer = FakeRecognizer(text="Hello", language="en")
    translator = FakeTranslator(result="Привет")
    pipeline, _, _, _ = _pipeline(recognizer, translator)

    # source == target and unsupported target are fixed by UserSettings.normalized()
    result = await pipeline.process(
        Path("input.ogg"),
        UserSettings(source="ru", target="ru", gender=Gender.FEMALE),
    )
    assert recognizer.calls[0][1] == "ru"
    assert translator.calls[0][1:] == ("ru", "en")
    assert result.target_code == "en"


async def test_concurrency_limit_serializes_jobs() -> None:
    translator = FakeTranslator(delay=0.05)
    pipeline, _, _, _ = _pipeline(translator=translator, max_concurrent_jobs=1)

    await asyncio.gather(
        pipeline.process(Path("one.ogg"), UserSettings(source="ru", target="en")),
        pipeline.process(Path("two.ogg"), UserSettings(source="ru", target="en")),
        pipeline.process(Path("three.ogg"), UserSettings(source="ru", target="en")),
    )

    assert translator.max_active == 1
    assert len(translator.calls) == 3


async def test_concurrency_limit_allows_parallel_jobs_when_configured() -> None:
    translator = FakeTranslator(delay=0.05)
    pipeline, _, _, _ = _pipeline(translator=translator, max_concurrent_jobs=2)

    await asyncio.gather(
        pipeline.process(Path("one.ogg"), UserSettings(source="ru", target="en")),
        pipeline.process(Path("two.ogg"), UserSettings(source="ru", target="en")),
    )

    assert translator.max_active == 2
