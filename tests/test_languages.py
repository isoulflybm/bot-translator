from __future__ import annotations

import pytest

from app.languages import (
    AUTO_CODE,
    AUTO_LABEL,
    DEFAULT_GENDER,
    DEFAULT_SOURCE,
    DEFAULT_TARGET,
    LANGUAGES,
    Gender,
    apply_language_choice,
    get_language,
    is_valid_source,
    is_valid_target,
    language_for_whisper,
    language_label,
)


def test_catalog_is_consistent() -> None:
    codes = [language.code for language in LANGUAGES]
    whisper_codes = [language.whisper_code for language in LANGUAGES]
    assert len(codes) == len(set(codes))
    assert len(whisper_codes) == len(set(whisper_codes))
    assert AUTO_CODE not in codes
    assert len(LANGUAGES) >= 30


def test_every_language_has_both_voice_genders() -> None:
    for language in LANGUAGES:
        assert language.female_voice != language.male_voice
        assert language.female_voice.startswith(language.male_voice.split("-")[0])
        assert language.voice_for(Gender.FEMALE) == language.female_voice
        assert language.voice_for(Gender.MALE) == language.male_voice
        assert language.voice_for("female") == language.female_voice
        assert language.voice_for("male") == language.male_voice


def test_voice_candidates_start_with_selected_voice_and_include_fallbacks() -> None:
    russian = get_language("ru")
    assert russian is not None
    female = russian.voice_candidates(Gender.FEMALE)
    male = russian.voice_candidates(Gender.MALE)
    assert female[0] == "ru-RU-SvetlanaNeural"
    assert male[0] == "ru-RU-DmitryNeural"
    assert len(female) == len(set(female)) >= 3
    assert len(male) == len(set(male)) >= 3
    assert "en-US-AvaMultilingualNeural" in female
    assert "en-US-AndrewMultilingualNeural" in male
    assert set(female).isdisjoint(set(male))

    for language in LANGUAGES:
        for gender in Gender:
            candidates = language.voice_candidates(gender)
            assert candidates[0] == language.voice_for(gender)
            assert len(candidates) == len(set(candidates)) >= 3

    english = get_language("en")
    assert english is not None
    assert english.voice_candidates(Gender.FEMALE)[:3] == (
        "en-US-AvaNeural",
        "en-US-EmmaNeural",
        "en-US-JennyNeural",
    )
    chinese = get_language("zh")
    assert chinese is not None
    assert chinese.voice_candidates(Gender.MALE)[:2] == (
        "zh-CN-YunxiNeural",
        "zh-CN-YunyangNeural",
    )


def test_chinese_uses_zh_cn_translation_and_chinese_voices() -> None:
    chinese = get_language("zh")
    assert chinese is not None
    assert chinese.whisper_code == "zh"
    assert chinese.translate_code == "zh-CN"
    assert chinese.female_voice == "zh-CN-XiaoxiaoNeural"
    assert chinese.male_voice == "zh-CN-YunxiNeural"


def test_defaults_are_valid() -> None:
    assert is_valid_source(DEFAULT_SOURCE)
    assert is_valid_target(DEFAULT_TARGET)
    assert DEFAULT_SOURCE != DEFAULT_TARGET
    assert DEFAULT_GENDER is Gender.FEMALE


def test_gender_labels() -> None:
    assert Gender.FEMALE.label_ru == "Женский"
    assert Gender.MALE.label_ru == "Мужской"
    assert Gender.FEMALE.title == "👩 Женский"
    assert Gender.MALE.title == "👨 Мужской"


def test_language_labels() -> None:
    assert language_label("ru") == "🇷🇺 Русский"
    assert language_label("en") == "🇬🇧 Английский"
    assert language_label(AUTO_CODE) == AUTO_LABEL
    assert language_label(None) == AUTO_LABEL
    assert language_label("be") == "🌐 BE"


def test_language_for_whisper() -> None:
    assert language_for_whisper("ru").code == "ru"
    assert language_for_whisper("zh").code == "zh"
    assert language_for_whisper("no").code == "no"
    assert language_for_whisper("be") is None
    assert language_for_whisper(None) is None


def test_validation_helpers() -> None:
    assert is_valid_source("auto")
    assert is_valid_source("ru")
    assert not is_valid_source("xx")
    assert not is_valid_target("auto")
    assert is_valid_target("ja")
    assert not is_valid_target("xx")


@pytest.mark.parametrize(
    ("source", "target", "kind", "code", "expected"),
    [
        ("ru", "en", "src", "en", ("en", "ru")),  # choosing current target as source swaps
        ("ru", "en", "src", "de", ("de", "en")),
        ("ru", "en", "src", "ru", ("ru", "en")),
        ("auto", "en", "src", "auto", ("auto", "en")),
        ("auto", "en", "src", "de", ("de", "en")),
        ("auto", "en", "src", "en", ("en", "ru")),  # no auto target: fall back to ru
        ("auto", "ru", "src", "ru", ("ru", "en")),  # no auto target: fall back to en
        ("ru", "en", "tgt", "ru", ("en", "ru")),  # choosing current source as target swaps
        ("ru", "en", "tgt", "de", ("ru", "de")),
        ("ru", "en", "tgt", "en", ("ru", "en")),
        ("auto", "en", "tgt", "en", ("auto", "en")),
        ("auto", "en", "tgt", "ru", ("auto", "ru")),
    ],
)
def test_apply_language_choice(
    source: str, target: str, kind: str, code: str, expected: tuple[str, str]
) -> None:
    assert apply_language_choice(source, target, kind, code) == expected


def test_apply_language_choice_rejects_unknown_kind() -> None:
    with pytest.raises(ValueError):
        apply_language_choice("ru", "en", "other", "de")
