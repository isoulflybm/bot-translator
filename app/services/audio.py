"""Audio conversion helpers built on ffmpeg/ffprobe."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from app.exceptions import AudioConversionError

logger = logging.getLogger(__name__)


async def convert_to_ogg_opus(
    source: Path,
    destination: Path,
    *,
    ffmpeg_bin: str = "ffmpeg",
    timeout: float = 120.0,
) -> None:
    """Convert any audio file into a Telegram-friendly OGG/Opus voice note."""
    command = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        "-vn",
        "-map_metadata",
        "-1",
        "-ac",
        "1",
        "-ar",
        "48000",
        "-c:a",
        "libopus",
        "-b:a",
        "48k",
        "-application",
        "voip",
        "-f",
        "ogg",
        str(destination),
    ]
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise AudioConversionError(f"Не удалось запустить ffmpeg: {exc}") from exc

    try:
        _, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except TimeoutError as exc:
        process.kill()
        await process.wait()
        raise AudioConversionError("ffmpeg не завершился вовремя") from exc

    if process.returncode != 0:
        details = stderr.decode("utf-8", errors="replace").strip()
        logger.error("ffmpeg failed with code %s: %s", process.returncode, details[:1000])
        raise AudioConversionError(f"ffmpeg завершился с кодом {process.returncode}")


async def probe_duration(
    path: Path,
    *,
    ffprobe_bin: str = "ffprobe",
    timeout: float = 15.0,
) -> float | None:
    """Return media duration in seconds, or ``None`` if it cannot be probed."""
    command = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(path),
    ]
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except (TimeoutError, OSError) as exc:
        logger.warning("ffprobe failed for %s: %s", path, exc)
        return None

    if process.returncode != 0:
        return None
    try:
        duration = float(stdout.decode("utf-8", errors="replace").strip())
    except ValueError:
        return None
    return duration if duration > 0 else None
