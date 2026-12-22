from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings
from app.main import _check_binaries, _load_settings

_ENV_KEYS = (
    "BOT_TOKEN",
    "TELEGRAM_BOT_TOKEN",
    "DB_PATH",
    "WHISPER_MODEL",
    "WHISPER_DEVICE",
    "WHISPER_COMPUTE_TYPE",
    "WHISPER_CPU_THREADS",
    "WHISPER_BEAM_SIZE",
    "WHISPER_DOWNLOAD_ROOT",
    "MAX_VOICE_SECONDS",
    "MAX_VOICE_BYTES",
    "MAX_CONCURRENT_JOBS",
    "TRANSLATION_TIMEOUT_SECONDS",
    "TTS_RETRIES",
    "TTS_TIMEOUT_SECONDS",
    "TTS_RATE",
    "TTS_VOLUME",
    "TTS_PITCH",
    "FFMPEG_BIN",
    "FFPROBE_BIN",
    "LOG_LEVEL",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_load_settings_without_token_exits_with_hint(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as exc_info:
        _load_settings()

    assert exc_info.value.code == 1
    output = capsys.readouterr().out
    assert "Не задан токен бота (BOT_TOKEN)" in output
    assert "@BotFather" in output


def test_load_settings_with_invalid_value_explains_error(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BOT_TOKEN", "123456:token")
    monkeypatch.setenv("MAX_VOICE_SECONDS", "not-a-number")

    with pytest.raises(SystemExit) as exc_info:
        _load_settings()

    assert exc_info.value.code == 1
    output = capsys.readouterr().out
    assert "Ошибка в настройках приложения" in output


def test_load_settings_reads_dotenv_file(
    clean_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "BOT_TOKEN=123456:from-dotenv\nWHISPER_MODEL=tiny\nMAX_VOICE_SECONDS=90\n",
        encoding="utf-8",
    )

    settings = _load_settings()

    assert settings.bot_token.get_secret_value() == "123456:from-dotenv"
    assert settings.whisper_model == "tiny"
    assert settings.max_voice_seconds == 90


def test_check_binaries_reports_missing_binary(capsys: pytest.CaptureFixture[str]) -> None:
    settings = Settings(
        _env_file=None,
        bot_token="123456:token",
        ffmpeg_bin="definitely-no-such-ffmpeg-binary",
        ffprobe_bin="definitely-no-such-ffprobe-binary",
    )

    with pytest.raises(SystemExit) as exc_info:
        _check_binaries(settings)

    assert exc_info.value.code == 1
    output = capsys.readouterr().out
    assert "definitely-no-such-ffmpeg-binary" in output
    assert "ffmpeg" in output


def test_check_binaries_accepts_existing_binaries() -> None:
    settings = Settings(
        _env_file=None,
        bot_token="123456:token",
        ffmpeg_bin="sh",
        ffprobe_bin="sh",
    )
    _check_binaries(settings)  # should not raise
