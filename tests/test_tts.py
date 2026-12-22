from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

import pytest

import app.services.tts as tts_module
from app.exceptions import AudioConversionError, SpeechSynthesisError
from app.services.tts import EdgeTTSSynthesizer


class FakeCommunicate:
    instances: ClassVar[list[FakeCommunicate]] = []
    failures_before_success: ClassVar[int] = 0
    write_audio: ClassVar[bytes] = b"ID3-fake-mp3-data" * 20

    def __init__(self, text: str, voice: str, **kwargs: Any) -> None:
        self.text = text
        self.voice = voice
        self.kwargs = kwargs
        self.attempt = len(FakeCommunicate.instances) + 1
        FakeCommunicate.instances.append(self)

    async def save(self, path: str) -> None:
        if self.attempt <= FakeCommunicate.failures_before_success:
            raise ConnectionError("service closed connection")
        Path(path).write_bytes(FakeCommunicate.write_audio)


@pytest.fixture
def fake_tts(monkeypatch: pytest.MonkeyPatch):
    FakeCommunicate.instances = []
    FakeCommunicate.failures_before_success = 0
    FakeCommunicate.write_audio = b"ID3-fake-mp3-data" * 20
    monkeypatch.setattr(tts_module.edge_tts, "Communicate", FakeCommunicate)

    converted: list[tuple[Path, Path]] = []

    async def fake_convert(source: Path, destination: Path, **kwargs: Any) -> None:
        converted.append((Path(source), Path(destination)))
        assert Path(source).read_bytes() == FakeCommunicate.write_audio
        Path(destination).write_bytes(b"OggS-fake-opus")

    async def fake_probe(path: Path, **kwargs: Any) -> float:
        return 1.75

    monkeypatch.setattr(tts_module, "convert_to_ogg_opus", fake_convert)
    monkeypatch.setattr(tts_module, "probe_duration", fake_probe)
    return converted


async def test_synthesize_success_and_parameters(fake_tts: list[tuple[Path, Path]]) -> None:
    synth = EdgeTTSSynthesizer(
        rate="+10%",
        volume="-5%",
        pitch="+2Hz",
        retries=3,
        timeout=30,
        retry_delay=0,
    )
    audio = await synth.synthesize("  Hello world  ", "en-US-AvaNeural")

    assert audio.data == b"OggS-fake-opus"
    assert audio.duration_seconds == 1.75
    assert audio.voice == "en-US-AvaNeural"
    assert len(FakeCommunicate.instances) == 1
    instance = FakeCommunicate.instances[0]
    assert instance.text == "Hello world"
    assert instance.voice == "en-US-AvaNeural"
    assert instance.kwargs["rate"] == "+10%"
    assert instance.kwargs["volume"] == "-5%"
    assert instance.kwargs["pitch"] == "+2Hz"
    assert instance.kwargs["max_retries"] == 1
    assert len(fake_tts) == 1
    # Temporary files are removed after returning bytes.
    assert not fake_tts[0][0].exists()
    assert not fake_tts[0][1].exists()


async def test_synthesize_retries_after_failure(fake_tts: list[tuple[Path, Path]]) -> None:
    FakeCommunicate.failures_before_success = 2
    synth = EdgeTTSSynthesizer(retries=3, retry_delay=0)

    audio = await synth.synthesize("Привет", "ru-RU-SvetlanaNeural")

    assert audio.data == b"OggS-fake-opus"
    assert len(FakeCommunicate.instances) == 3


async def test_synthesize_gives_up_after_all_retries(fake_tts: list[tuple[Path, Path]]) -> None:
    FakeCommunicate.failures_before_success = 10
    synth = EdgeTTSSynthesizer(retries=3, retry_delay=0)

    with pytest.raises(SpeechSynthesisError):
        await synth.synthesize("Привет", "ru-RU-SvetlanaNeural")

    assert len(FakeCommunicate.instances) == 3
    assert fake_tts == []


async def test_synthesize_uses_fallback_voice_when_primary_fails(
    fake_tts: list[tuple[Path, Path]],
) -> None:
    FakeCommunicate.failures_before_success = 3
    synth = EdgeTTSSynthesizer(retries=3, retry_delay=0)

    audio = await synth.synthesize(
        "Привет",
        (
            "ru-RU-SvetlanaNeural",
            "en-US-AvaMultilingualNeural",
            "en-US-EmmaMultilingualNeural",
        ),
    )

    assert audio.voice == "en-US-AvaMultilingualNeural"
    assert [instance.voice for instance in FakeCommunicate.instances] == [
        "ru-RU-SvetlanaNeural",
        "ru-RU-SvetlanaNeural",
        "ru-RU-SvetlanaNeural",
        "en-US-AvaMultilingualNeural",
    ]


async def test_synthesize_tries_each_fallback_voice_once(
    fake_tts: list[tuple[Path, Path]],
) -> None:
    FakeCommunicate.failures_before_success = 100
    synth = EdgeTTSSynthesizer(retries=2, retry_delay=0)

    with pytest.raises(SpeechSynthesisError):
        await synth.synthesize(
            "Привет",
            ("primary-voice", "fallback-1", "fallback-2"),
        )

    assert [instance.voice for instance in FakeCommunicate.instances] == [
        "primary-voice",
        "primary-voice",
        "fallback-1",
        "fallback-2",
    ]
    assert fake_tts == []


async def test_synthesize_backoff_delays_grow_exponentially(
    fake_tts: list[tuple[Path, Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    FakeCommunicate.failures_before_success = 3
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(tts_module.asyncio, "sleep", fake_sleep)
    synth = EdgeTTSSynthesizer(retries=3, retry_delay=1.5)

    audio = await synth.synthesize("Привет", ("primary", "fallback"))
    assert audio.voice == "fallback"
    assert sleeps == [1.5, 3.0]


async def test_synthesize_rejects_empty_service_audio(fake_tts: list[tuple[Path, Path]]) -> None:
    FakeCommunicate.write_audio = b""
    synth = EdgeTTSSynthesizer(retries=2, retry_delay=0)

    with pytest.raises(SpeechSynthesisError):
        await synth.synthesize("Привет", "ru-RU-SvetlanaNeural")
    assert len(FakeCommunicate.instances) == 2


async def test_synthesize_rejects_empty_text(fake_tts: list[tuple[Path, Path]]) -> None:
    synth = EdgeTTSSynthesizer(retries=1, retry_delay=0)
    with pytest.raises(SpeechSynthesisError):
        await synth.synthesize("   ", "ru-RU-SvetlanaNeural")
    assert FakeCommunicate.instances == []


async def test_synthesize_wraps_conversion_error(
    monkeypatch: pytest.MonkeyPatch, fake_tts: list[tuple[Path, Path]]
) -> None:
    async def failing_convert(source: Path, destination: Path, **kwargs: Any) -> None:
        raise AudioConversionError("ffmpeg failed")

    monkeypatch.setattr(tts_module, "convert_to_ogg_opus", failing_convert)
    synth = EdgeTTSSynthesizer(retries=1, retry_delay=0)

    with pytest.raises(SpeechSynthesisError):
        await synth.synthesize("Привет", "ru-RU-SvetlanaNeural")


async def test_synthesize_respects_timeout(
    monkeypatch: pytest.MonkeyPatch, fake_tts: list[tuple[Path, Path]]
) -> None:
    import asyncio

    class SlowCommunicate(FakeCommunicate):
        async def save(self, path: str) -> None:
            await asyncio.sleep(5)

    monkeypatch.setattr(tts_module.edge_tts, "Communicate", SlowCommunicate)
    synth = EdgeTTSSynthesizer(retries=2, timeout=0.01, retry_delay=0)

    with pytest.raises(SpeechSynthesisError):
        await synth.synthesize("Привет", "ru-RU-SvetlanaNeural")
    assert len(SlowCommunicate.instances) == 2
