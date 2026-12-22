"""Text translation via free Google Translate web endpoints with fallbacks.

The official Google Cloud Translation API needs a billing-enabled key, so this
module uses the public web endpoints that power the browser translator. They
are free and need no key, but are unofficial and may be rate-limited. If the
first endpoint fails, two fallbacks are attempted before giving up.
"""

from __future__ import annotations

import html
import logging
from typing import Any

import httpx

from app.exceptions import TranslationError
from app.text_utils import normalize_text

logger = logging.getLogger(__name__)

CLIENTS5_URL = "https://clients5.google.com/translate_a/t"
GOOGLE_SINGLE_URL = "https://translate.googleapis.com/translate_a/single"
MYMEMORY_URL = "https://api.mymemory.translated.net/get"

GOOGLE_CHUNK_LIMIT = 4000
MYMEMORY_CHUNK_LIMIT = 450

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
}


class GoogleTranslator:
    def __init__(
        self,
        *,
        timeout: float = 15.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            headers=_DEFAULT_HEADERS,
            follow_redirects=True,
        )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def translate(self, text: str, source: str, target: str) -> str:
        text = normalize_text(text)
        if not text:
            raise TranslationError("Пустой текст для перевода")

        chunks = _split_text(text, GOOGLE_CHUNK_LIMIT)
        translated_chunks: list[str] = []
        for chunk in chunks:
            translated = await self._translate_chunk(chunk, source, target)
            translated_chunks.append(translated.strip())

        result = normalize_text(" ".join(part for part in translated_chunks if part))
        if not result:
            raise TranslationError("Сервис перевода вернул пустой результат")
        return result

    async def _translate_chunk(self, text: str, source: str, target: str) -> str:
        errors: list[str] = []

        for name, func in (
            ("clients5", self._via_clients5),
            ("googleapis", self._via_google_single),
        ):
            try:
                return await func(text, source, target)
            except (httpx.HTTPError, ValueError, TranslationError) as exc:
                errors.append(f"{name}: {exc}")
                logger.warning("Translation provider %s failed: %s", name, exc)

        if source != "auto":
            try:
                return await self._via_mymemory(text, source, target)
            except (httpx.HTTPError, ValueError, TranslationError) as exc:
                errors.append(f"mymemory: {exc}")
                logger.warning("Translation provider mymemory failed: %s", exc)

        raise TranslationError("Все сервисы перевода недоступны: " + "; ".join(errors))

    async def _via_clients5(self, text: str, source: str, target: str) -> str:
        response = await self._client.post(
            CLIENTS5_URL,
            params={"client": "dict-chrome-ex", "sl": source, "tl": target},
            data={"q": text},
        )
        if response.status_code != 200:
            raise TranslationError(f"HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise TranslationError("Некорректный JSON") from exc
        return _parse_clients5_response(data)

    async def _via_google_single(self, text: str, source: str, target: str) -> str:
        response = await self._client.post(
            GOOGLE_SINGLE_URL,
            params={"client": "gtx", "sl": source, "tl": target, "dt": "t"},
            data={"q": text},
        )
        if response.status_code != 200:
            raise TranslationError(f"HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise TranslationError("Некорректный JSON") from exc
        return _parse_google_single_response(data)

    async def _via_mymemory(self, text: str, source: str, target: str) -> str:
        pieces = _split_text(text, MYMEMORY_CHUNK_LIMIT)
        translated_pieces: list[str] = []
        langpair = f"{source}|{target}"
        for piece in pieces:
            response = await self._client.get(
                MYMEMORY_URL,
                params={"q": piece, "langpair": langpair},
            )
            if response.status_code != 200:
                raise TranslationError(f"HTTP {response.status_code}")
            try:
                data: Any = response.json()
            except ValueError as exc:
                raise TranslationError("Некорректный JSON") from exc
            if not isinstance(data, dict):
                raise TranslationError("Неожиданный формат ответа")
            response_data = data.get("responseData")
            translated = response_data.get("translatedText") if isinstance(response_data, dict) else None
            status = data.get("responseStatus")
            if str(status) != "200" or not isinstance(translated, str):
                raise TranslationError(f"responseStatus={status!r}")
            if translated.upper().startswith("MYMEMORY WARNING"):
                raise TranslationError("Исчерпан лимит MyMemory")
            translated = html.unescape(translated).strip()
            if not translated:
                raise TranslationError("Пустой ответ")
            translated_pieces.append(translated)

        result = normalize_text(" ".join(translated_pieces))
        if not result:
            raise TranslationError("Пустой ответ")
        return result


def _parse_clients5_response(data: Any) -> str:
    """Parse both known response shapes of clients5.google.com/translate_a/t.

    Explicit source language: ``["translated text"]`` (or several strings).
    Auto source language: ``[["translated text", "detected_source"]]``.
    """
    result = ""
    if isinstance(data, list) and data:
        if all(isinstance(item, str) for item in data):
            result = "".join(data)
        elif isinstance(data[0], list):
            parts: list[str] = []
            for item in data:
                if isinstance(item, list) and item and isinstance(item[0], str):
                    parts.append(item[0])
                elif isinstance(item, str):
                    # Not expected for this shape, but harmless to accept.
                    parts.append(item)
            result = "".join(parts)
        elif isinstance(data[0], str):
            result = data[0]

    result = html.unescape(result).strip()
    if not result:
        raise TranslationError("Пустой или неожиданный ответ clients5")
    return result


def _parse_google_single_response(data: Any) -> str:
    """Parse the nested array returned by translate.googleapis.com/translate_a/single."""
    if not isinstance(data, list) or not data or not isinstance(data[0], list):
        raise TranslationError("Неожиданный ответ translate.googleapis.com")
    parts: list[str] = []
    for segment in data[0]:
        if isinstance(segment, list) and segment and isinstance(segment[0], str):
            parts.append(segment[0])
    result = html.unescape("".join(parts)).strip()
    if not result:
        raise TranslationError("Пустой ответ translate.googleapis.com")
    return result


_SENTENCE_SEPARATORS = (". ", "! ", "? ", "… ", "; ", ", ")


def _split_text(text: str, max_chars: int) -> list[str]:
    """Split normalized text into chunks, preferring sentence boundaries."""
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    rest = text
    while len(rest) > max_chars:
        window = rest[: max_chars + 1]
        cut = 0
        for separator in _SENTENCE_SEPARATORS:
            index = window.rfind(separator)
            if index != -1:
                candidate = index + 1  # keep the punctuation, drop the space
                cut = max(cut, candidate)
        if cut < max_chars // 2:
            space_index = window.rfind(" ")
            if space_index > max_chars // 2:
                cut = space_index
            else:
                cut = max_chars
        chunk = rest[:cut].strip()
        if chunk:
            chunks.append(chunk)
        rest = rest[cut:].strip()

    if rest:
        chunks.append(rest)
    return chunks
