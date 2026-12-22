"""Application settings loaded from environment variables / .env."""

from __future__ import annotations

from pathlib import Path

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    bot_token: SecretStr = Field(
        validation_alias=AliasChoices("BOT_TOKEN", "TELEGRAM_BOT_TOKEN"),
        description="Telegram bot token from @BotFather",
    )

    db_path: Path = Path("data/bot.db")

    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_cpu_threads: int = Field(default=4, ge=1, le=128)
    whisper_beam_size: int = Field(default=5, ge=1, le=10)
    whisper_download_root: Path = Path("models")

    max_voice_seconds: int = Field(default=300, ge=5, le=3600)
    max_voice_bytes: int = Field(default=20 * 1024 * 1024, ge=1024 * 1024)
    max_concurrent_jobs: int = Field(default=1, ge=1, le=16)

    translation_timeout_seconds: float = Field(default=15.0, gt=0, le=120)

    tts_retries: int = Field(default=3, ge=1, le=10)
    tts_timeout_seconds: float = Field(default=180.0, gt=0, le=600)
    tts_rate: str = "+0%"
    tts_volume: str = "+0%"
    tts_pitch: str = "+0Hz"

    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"

    log_level: str = "INFO"

    @field_validator("bot_token")
    @classmethod
    def _validate_bot_token(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("токен бота не может быть пустым")
        return value

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        level = value.strip().upper()
        if level not in {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}:
            raise ValueError("допустимы CRITICAL, ERROR, WARNING, INFO или DEBUG")
        return level
