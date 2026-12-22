"""Text-to-speech using Microsoft Edge neural voices (edge-tts) + ffmpeg."""

from __future__ import annotations

import asyncio
import logging
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import edge_tts

from app.exceptions import AudioConversionError, SpeechSynthesisError
from app.services.audio import convert_to_ogg_opus, probe_duration

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SynthesizedAudio:
    data: bytes
    duration_seconds: float | None
    voice: str


class SpeechSynthesizer(Protocol):
    async def synthesize(self, text: str, voices: str | Sequence[str]) -> SynthesizedAudio: ...


class EdgeTTSSynthesizer:
    def __init__(
        self,
        *,
        ffmpeg_bin: str = "ffmpeg",
        ffprobe_bin: str = "ffprobe",
        rate: str = "+0%",
        volume: str = "+0%",
        pitch: str = "+0Hz",
        retries: int = 3,
        timeout: float = 180.0,
        retry_delay: float = 1.0,
    ) -> None:
        self.ffmpeg_bin = ffmpeg_bin
        self.ffprobe_bin = ffprobe_bin
        self.rate = rate
        self.volume = volume
        self.pitch = pitch
        self.retries = max(1, retries)
        self.timeout = timeout
        self.retry_delay = retry_delay

    async def synthesize(self, text: str, voices: str | Sequence[str]) -> SynthesizedAudio:
        text = text.strip()
        if not text:
            raise SpeechSynthesisError("Пустой текст для озвучки")

        if isinstance(voices, str):
            candidates = (voices,)
        else:
            candidates = tuple(dict.fromkeys(voice for voice in voices if voice))
        if not candidates:
            raise SpeechSynthesisError("Не выбран голос для озвучки")

        with tempfile.TemporaryDirectory(prefix="tts_") as tmp_dir:
            tmp_path = Path(tmp_dir)
            mp3_path = tmp_path / "speech.mp3"
            ogg_path = tmp_path / "speech.ogg"

            last_error: Exception | None = None
            for voice_index, voice in enumerate(candidates):
                # The selected voice gets the configured number of attempts with
                # exponential backoff; each fallback voice gets one attempt.
                attempts = self.retries if voice_index == 0 else 1
                voice_failed = False
                for attempt in range(1, attempts + 1):
                    try:
                        mp3_path.unlink(missing_ok=True)
                        communicate = edge_tts.Communicate(
                            text,
                            voice,
                            rate=self.rate,
                            volume=self.volume,
                            pitch=self.pitch,
                            max_retries=1,
                        )
                        await asyncio.wait_for(communicate.save(str(mp3_path)), timeout=self.timeout)
                        if not mp3_path.exists() or mp3_path.stat().st_size < 100:
                            raise SpeechSynthesisError("Сервис озвучки вернул пустой файл")
                        voice_failed = False
                        break
                    except Exception as exc:  # noqa: BLE001 - retry any network/service error
                        voice_failed = True
                        last_error = exc
                        logger.warning(
                            "Edge TTS attempt %d/%d failed "
                            "(voice %s, candidate %d/%d): %s",
                            attempt,
                            attempts,
                            voice,
                            voice_index + 1,
                            len(candidates),
                            exc,
                        )
                        if attempt < attempts:
                            delay = min(8.0, self.retry_delay * (2 ** (attempt - 1)))
                            await asyncio.sleep(delay)

                if voice_failed:
                    continue

                try:
                    await convert_to_ogg_opus(mp3_path, ogg_path, ffmpeg_bin=self.ffmpeg_bin)
                    duration = await probe_duration(ogg_path, ffprobe_bin=self.ffprobe_bin)
                    data = ogg_path.read_bytes()
                except AudioConversionError as exc:
                    raise SpeechSynthesisError("Не удалось конвертировать аудио") from exc
                except OSError as exc:
                    raise SpeechSynthesisError("Не удалось прочитать аудио") from exc

                if not data:
                    raise SpeechSynthesisError("Сервис озвучки вернул пустой файл")
                if voice_index > 0:
                    logger.warning("Used fallback TTS voice %s", voice)
                return SynthesizedAudio(data=data, duration_seconds=duration, voice=voice)

            raise SpeechSynthesisError("Сервис озвучки недоступен") from last_error
