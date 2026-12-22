"""Speech-to-text using a local faster-whisper model."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from faster_whisper import WhisperModel

from app.exceptions import NoSpeechError
from app.text_utils import normalize_text

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RecognitionResult:
    text: str
    language: str


class SpeechRecognizer(Protocol):
    def transcribe(self, audio_path: Path, language: str | None = None) -> RecognitionResult: ...


class WhisperRecognizer:
    """Thin synchronous wrapper around faster-whisper (run it in a worker thread)."""

    def __init__(
        self,
        model_name: str = "small",
        *,
        device: str = "cpu",
        compute_type: str = "int8",
        cpu_threads: int = 4,
        beam_size: int = 5,
        download_root: str | Path = "models",
        local_files_only: bool = False,
    ) -> None:
        self.beam_size = beam_size
        root = Path(download_root)
        root.mkdir(parents=True, exist_ok=True)
        self._model = WhisperModel(
            model_name,
            device=device,
            compute_type=compute_type,
            cpu_threads=cpu_threads,
            download_root=str(root),
            local_files_only=local_files_only,
        )

    def transcribe(self, audio_path: Path, language: str | None = None) -> RecognitionResult:
        segments, info = self._model.transcribe(
            str(audio_path),
            language=language,
            beam_size=self.beam_size,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        text = normalize_text(" ".join(segment.text.strip() for segment in segments))
        if not text:
            raise NoSpeechError("Speech recognition returned no text")
        detected_language = info.language or language or "auto"
        logger.info(
            "Recognized %d chars (language=%s, probability=%.2f, duration=%.1fs)",
            len(text),
            detected_language,
            info.language_probability,
            info.duration,
        )
        return RecognitionResult(text=text, language=detected_language)
