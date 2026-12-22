from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings


def _clear_token_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("BOT_TOKEN", "TELEGRAM_BOT_TOKEN"):
        monkeypatch.delenv(name, raising=False)


def test_settings_load_from_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _clear_token_env(monkeypatch)
    monkeypatch.setenv("BOT_TOKEN", "123456:secret")
    monkeypatch.setenv("WHISPER_MODEL", "base")
    monkeypatch.setenv("MAX_VOICE_SECONDS", "120")
    monkeypatch.setenv("WHISPER_DOWNLOAD_ROOT", str(tmp_path / "models"))
    monkeypatch.setenv("LOG_LEVEL", "debug")

    settings = Settings(_env_file=None)
    assert settings.bot_token.get_secret_value() == "123456:secret"
    assert settings.whisper_model == "base"
    assert settings.max_voice_seconds == 120
    assert settings.whisper_download_root == tmp_path / "models"
    assert settings.log_level == "DEBUG"
    assert settings.max_concurrent_jobs == 1
    assert settings.whisper_compute_type == "int8"


def test_settings_accepts_telegram_bot_token_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_token_env(monkeypatch)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "999:other")
    settings = Settings(_env_file=None)
    assert settings.bot_token.get_secret_value() == "999:other"


def test_settings_missing_token(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_token_env(monkeypatch)
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)
    locations = {str(error["loc"][0]).lower() for error in exc_info.value.errors()}
    assert locations & {"bot_token", "telegram_bot_token"}


def test_settings_empty_token(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_token_env(monkeypatch)
    monkeypatch.setenv("BOT_TOKEN", "   ")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize("level", ["TRACE", "", "verbose"])
def test_settings_rejects_bad_log_level(monkeypatch: pytest.MonkeyPatch, level: str) -> None:
    _clear_token_env(monkeypatch)
    monkeypatch.setenv("BOT_TOKEN", "123:abc")
    monkeypatch.setenv("LOG_LEVEL", level)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("MAX_VOICE_SECONDS", "1"),
        ("MAX_CONCURRENT_JOBS", "0"),
        ("TTS_RETRIES", "0"),
        ("WHISPER_BEAM_SIZE", "99"),
    ],
)
def test_settings_rejects_out_of_range_values(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    _clear_token_env(monkeypatch)
    monkeypatch.setenv("BOT_TOKEN", "123:abc")
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
