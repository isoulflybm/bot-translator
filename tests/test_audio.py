from __future__ import annotations

import asyncio
import json
import math
import shutil
import struct
import subprocess
import wave
from pathlib import Path

import pytest

from app.exceptions import AudioConversionError
from app.services.audio import convert_to_ogg_opus, probe_duration

ffmpeg_missing = shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None
requires_ffmpeg = pytest.mark.skipif(ffmpeg_missing, reason="ffmpeg/ffprobe not installed")


def _make_wav(path: Path, seconds: float = 0.4, rate: int = 16000) -> None:
    frames = int(seconds * rate)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        data = bytearray()
        for index in range(frames):
            sample = int(12000 * math.sin(2 * math.pi * 440 * index / rate))
            data.extend(struct.pack("<h", sample))
        wav.writeframes(bytes(data))


@requires_ffmpeg
async def test_convert_to_ogg_opus_and_probe_duration(tmp_path: Path) -> None:
    source = tmp_path / "tone.wav"
    destination = tmp_path / "voice.ogg"
    _make_wav(source, seconds=0.5)

    await convert_to_ogg_opus(source, destination)

    assert destination.exists()
    head = destination.read_bytes()[:4]
    assert head == b"OggS"

    duration = await probe_duration(destination)
    assert duration is not None
    assert 0.3 <= duration <= 0.8

    probe = await asyncio.to_thread(
        subprocess.run,
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_name,sample_rate,channels",
            "-of",
            "json",
            str(destination),
        ],
        capture_output=True,
        check=True,
        text=True,
    )
    stream = json.loads(probe.stdout)["streams"][0]
    assert stream["codec_name"] == "opus"
    assert stream["sample_rate"] == "48000"
    assert stream["channels"] == 1


@requires_ffmpeg
async def test_convert_invalid_source_raises(tmp_path: Path) -> None:
    source = tmp_path / "missing.wav"
    destination = tmp_path / "voice.ogg"
    with pytest.raises(AudioConversionError):
        await convert_to_ogg_opus(source, destination)


async def test_probe_duration_missing_file_returns_none(tmp_path: Path) -> None:
    assert await probe_duration(tmp_path / "missing.ogg") is None


async def test_convert_missing_ffmpeg_binary_raises(tmp_path: Path) -> None:
    source = tmp_path / "input.mp3"
    source.write_bytes(b"not audio")
    with pytest.raises(AudioConversionError):
        await convert_to_ogg_opus(
            source,
            tmp_path / "out.ogg",
            ffmpeg_bin="definitely-no-such-ffmpeg-binary",
        )
