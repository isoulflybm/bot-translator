"""Supported languages and their speech/translation/voice settings."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Gender(str, Enum):
    FEMALE = "female"
    MALE = "male"

    @property
    def label_ru(self) -> str:
        return "Женский" if self is Gender.FEMALE else "Мужской"

    @property
    def emoji(self) -> str:
        return "👩" if self is Gender.FEMALE else "👨"

    @property
    def title(self) -> str:
        return f"{self.emoji} {self.label_ru}"


@dataclass(frozen=True, slots=True)
class Language:
    code: str
    name_ru: str
    native_name: str
    flag: str
    whisper_code: str
    translate_code: str
    female_voice: str
    male_voice: str

    @property
    def label(self) -> str:
        return f"{self.flag} {self.name_ru}"

    def voice_for(self, gender: Gender | str) -> str:
        gender = Gender(gender)
        return self.female_voice if gender is Gender.FEMALE else self.male_voice

    def voice_candidates(self, gender: Gender | str) -> tuple[str, ...]:
        """Return the selected voice followed by same-gender fallback voices."""
        gender = Gender(gender)
        extras = _EXTRA_VOICES.get(self.code, {}).get(gender, ())
        candidates: list[str] = []
        for voice in (
            self.voice_for(gender),
            *extras,
            *_MULTILINGUAL_FALLBACKS[gender],
        ):
            if voice not in candidates:
                candidates.append(voice)
        return tuple(candidates)


AUTO_CODE = "auto"
AUTO_LABEL = "🌐 Определить автоматически"

DEFAULT_SOURCE = "ru"
DEFAULT_TARGET = "en"
DEFAULT_GENDER = Gender.FEMALE

# Voice names are from the Microsoft Edge online TTS catalogue (edge-tts).
# Languages are ordered roughly by popularity among Russian-speaking users.
LANGUAGES: tuple[Language, ...] = (
    Language("ru", "Русский", "Русский", "🇷🇺", "ru", "ru", "ru-RU-SvetlanaNeural", "ru-RU-DmitryNeural"),
    Language("en", "Английский", "English", "🇬🇧", "en", "en", "en-US-AvaNeural", "en-US-AndrewNeural"),
    Language("uk", "Украинский", "Українська", "🇺🇦", "uk", "uk", "uk-UA-PolinaNeural", "uk-UA-OstapNeural"),
    Language("de", "Немецкий", "Deutsch", "🇩🇪", "de", "de", "de-DE-TanjaNeural", "de-DE-ChristophNeural"),
    Language("fr", "Французский", "Français", "🇫🇷", "fr", "fr", "fr-FR-YvetteNeural", "fr-FR-YvesNeural"),
    Language("es", "Испанский", "Español", "🇪🇸", "es", "es", "es-ES-XimenaNeural", "es-ES-AlvaroNeural"),
    Language("it", "Итальянский", "Italiano", "🇮🇹", "it", "it", "it-IT-IsabellaNeural", "it-IT-DiegoNeural"),
    Language("pt", "Португальский", "Português (Brasil)", "🇧🇷", "pt", "pt", "pt-BR-FranciscaNeural", "pt-BR-AntonioNeural"),
    Language("pl", "Польский", "Polski", "🇵🇱", "pl", "pl", "pl-PL-ZofiaNeural", "pl-PL-MarekNeural"),
    Language("tr", "Турецкий", "Türkçe", "🇹🇷", "tr", "tr", "tr-TR-EmelNeural", "tr-TR-AhmetNeural"),
    Language("zh", "Китайский", "中文", "🇨🇳", "zh", "zh-CN", "zh-CN-XiaoxiaoNeural", "zh-CN-YunxiNeural"),
    Language("ja", "Японский", "日本語", "🇯🇵", "ja", "ja", "ja-JP-NanamiNeural", "ja-JP-KeitaNeural"),
    Language("ko", "Корейский", "한국어", "🇰🇷", "ko", "ko", "ko-KR-SunHiNeural", "ko-KR-InJoonNeural"),
    Language("ar", "Арабский", "العربية", "🇸🇦", "ar", "ar", "ar-SA-ZariyahNeural", "ar-SA-HamedNeural"),
    Language("kk", "Казахский", "Қазақша", "🇰🇿", "kk", "kk", "kk-KZ-AigulNeural", "kk-KZ-DauletNeural"),
    Language("uz", "Узбекский", "Oʻzbekcha", "🇺🇿", "uz", "uz", "uz-UZ-MadinaNeural", "uz-UZ-SardorNeural"),
    Language("hi", "Хинди", "हिन्दी", "🇮🇳", "hi", "hi", "hi-IN-SwaraNeural", "hi-IN-MadhurNeural"),
    Language("he", "Иврит", "עברית", "🇮🇱", "he", "he", "he-IL-HilaNeural", "he-IL-AvriNeural"),
    Language("fa", "Персидский", "فارسی", "🇮🇷", "fa", "fa", "fa-IR-DilaraNeural", "fa-IR-FaridNeural"),
    Language("id", "Индонезийский", "Bahasa Indonesia", "🇮🇩", "id", "id", "id-ID-GadisNeural", "id-ID-ArdiNeural"),
    Language("vi", "Вьетнамский", "Tiếng Việt", "🇻🇳", "vi", "vi", "vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural"),
    Language("th", "Тайский", "ไทย", "🇹🇭", "th", "th", "th-TH-PremwadeeNeural", "th-TH-NiwatNeural"),
    Language("nl", "Нидерландский", "Nederlands", "🇳🇱", "nl", "nl", "nl-NL-ColetteNeural", "nl-NL-MaartenNeural"),
    Language("sv", "Шведский", "Svenska", "🇸🇪", "sv", "sv", "sv-SE-SofieNeural", "sv-SE-MattiasNeural"),
    Language("cs", "Чешский", "Čeština", "🇨🇿", "cs", "cs", "cs-CZ-VlastaNeural", "cs-CZ-AntoninNeural"),
    Language("ro", "Румынский", "Română", "🇷🇴", "ro", "ro", "ro-RO-AlinaNeural", "ro-RO-EmilNeural"),
    Language("el", "Греческий", "Ελληνικά", "🇬🇷", "el", "el", "el-GR-AthinaNeural", "el-GR-NestorasNeural"),
    Language("hu", "Венгерский", "Magyar", "🇭🇺", "hu", "hu", "hu-HU-NoemiNeural", "hu-HU-TamasNeural"),
    Language("fi", "Финский", "Suomi", "🇫🇮", "fi", "fi", "fi-FI-NooraNeural", "fi-FI-HarriNeural"),
    Language("da", "Датский", "Dansk", "🇩🇰", "da", "da", "da-DK-ChristelNeural", "da-DK-JeppeNeural"),
    Language("no", "Норвежский", "Norsk", "🇳🇴", "no", "no", "nb-NO-PernilleNeural", "nb-NO-FinnNeural"),
    Language("bg", "Болгарский", "Български", "🇧🇬", "bg", "bg", "bg-BG-KalinaNeural", "bg-BG-BorislavNeural"),
    Language("sr", "Сербский", "Српски", "🇷🇸", "sr", "sr", "sr-RS-SophieNeural", "sr-RS-NicholasNeural"),
    Language("hr", "Хорватский", "Hrvatski", "🇭🇷", "hr", "hr", "hr-HR-GabrijelaNeural", "hr-HR-SreckoNeural"),
    Language("sk", "Словацкий", "Slovenčina", "🇸🇰", "sk", "sk", "sk-SK-ViktoriaNeural", "sk-SK-LukasNeural"),
    Language("ka", "Грузинский", "ქართული", "🇬🇪", "ka", "ka", "ka-GE-EkaNeural", "ka-GE-GiorgiNeural"),
    Language("az", "Азербайджанский", "Azərbaycanca", "🇦🇿", "az", "az", "az-AZ-BanuNeural", "az-AZ-BabekNeural"),
)

# Extra native voices used before falling back to English multilingual voices.
_EXTRA_VOICES: dict[str, dict[Gender, tuple[str, ...]]] = {
    "en": {
        Gender.FEMALE: ("en-US-EmmaNeural", "en-US-JennyNeural"),
        Gender.MALE: ("en-US-BrianNeural", "en-US-ChristopherNeural"),
    },
    "zh": {
        Gender.FEMALE: ("zh-CN-XiaoyiNeural",),
        Gender.MALE: ("zh-CN-YunyangNeural",),
    },
    "ko": {
        Gender.MALE: ("ko-KR-InJoonNeural",),
    },
    "nl": {
        Gender.FEMALE: ("nl-NL-FennaNeural",),
    },
}

# Microsoft's multilingual voices reliably pronounce many languages. They are
# the last line of defence when native voices are temporarily unavailable
# (Edge TTS occasionally drops requests for a popular voice in bursts).
_MULTILINGUAL_FALLBACKS: dict[Gender, tuple[str, ...]] = {
    Gender.FEMALE: ("en-US-AvaMultilingualNeural", "en-US-EmmaMultilingualNeural"),
    Gender.MALE: ("en-US-AndrewMultilingualNeural", "en-US-BrianMultilingualNeural"),
}

_BY_CODE: dict[str, Language] = {language.code: language for language in LANGUAGES}
_BY_WHISPER_CODE: dict[str, Language] = {language.whisper_code: language for language in LANGUAGES}


def get_language(code: str | None) -> Language | None:
    if not code:
        return None
    return _BY_CODE.get(code)


def language_for_whisper(code: str | None) -> Language | None:
    if not code:
        return None
    return _BY_WHISPER_CODE.get(code)


def language_label(code: str | None) -> str:
    if not code or code == AUTO_CODE:
        return AUTO_LABEL
    language = get_language(code)
    if language is not None:
        return language.label
    # Speech recognition can detect languages outside the menu (e.g. Belarusian).
    return f"🌐 {code.upper()}"


def is_valid_source(code: str) -> bool:
    return code == AUTO_CODE or code in _BY_CODE


def is_valid_target(code: str) -> bool:
    return code in _BY_CODE


def apply_language_choice(source: str, target: str, kind: str, code: str) -> tuple[str, str]:
    """Apply a language selection and return the new ``(source, target)`` pair.

    If the user picks the language that is currently used on the other side,
    the pair is swapped automatically. When the source was "auto", it falls
    back to a sensible concrete language instead of producing ``X -> X``.
    """
    if kind == "src":
        if code == AUTO_CODE:
            return AUTO_CODE, target
        if code == target:
            if source != AUTO_CODE and source != code:
                return code, source
            fallback = "ru" if code != "ru" else "en"
            return code, fallback
        return code, target
    if kind == "tgt":
        if code == source:
            return target, code
        return source, code
    raise ValueError(f"Unknown language kind: {kind!r}")
