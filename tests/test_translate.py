from __future__ import annotations

import json
from collections.abc import Callable
from urllib.parse import parse_qs

import httpx
import pytest

from app.exceptions import TranslationError
from app.services.translate import (
    CLIENTS5_URL,
    GOOGLE_SINGLE_URL,
    MYMEMORY_URL,
    GoogleTranslator,
    _parse_clients5_response,
    _parse_google_single_response,
    _split_text,
)


def _form(request: httpx.Request) -> dict[str, list[str]]:
    return parse_qs(request.content.decode("utf-8"))


def _translator(handler: Callable[[httpx.Request], httpx.Response]) -> GoogleTranslator:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GoogleTranslator(client=client)


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (["Hello!"], "Hello!"),
        (["Hello ", "world!"], "Hello world!"),
        ([["Привет!", "ru"]], "Привет!"),
        ([["Hello. ", "en"], ["How are you?", "en"]], "Hello. How are you?"),
        (["Tom &amp; Jerry"], "Tom & Jerry"),
    ],
)
def test_parse_clients5_response(payload: object, expected: str) -> None:
    assert _parse_clients5_response(payload) == expected


@pytest.mark.parametrize(
    "payload",
    [None, "", [], ["   "], [["", "ru"]], {"unexpected": True}, [123]],
)
def test_parse_clients5_response_rejects_bad_payload(payload: object) -> None:
    with pytest.raises(TranslationError):
        _parse_clients5_response(payload)


def test_parse_google_single_response() -> None:
    payload = [
        [["Hello ", "Привет ", None, None, 10], ["world!", "мир!", None, None, 10]],
        None,
        "ru",
    ]
    assert _parse_google_single_response(payload) == "Hello world!"


@pytest.mark.parametrize("payload", [None, [], "text", [["oops"]], [[[""]]]])
def test_parse_google_single_response_rejects_bad_payload(payload: object) -> None:
    with pytest.raises(TranslationError):
        _parse_google_single_response(payload)


async def test_translate_via_clients5_explicit_language() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert str(request.url).startswith(CLIENTS5_URL)
        assert request.method == "POST"
        assert request.url.params["sl"] == "ru"
        assert request.url.params["tl"] == "en"
        assert request.url.params["client"] == "dict-chrome-ex"
        assert _form(request)["q"] == ["Привет! Как дела?"]
        return httpx.Response(200, json=["Hello! How are you?"])

    translator = _translator(handler)
    try:
        result = await translator.translate("  Привет!   Как   дела?  ", "ru", "en")
    finally:
        await translator.close()
    assert result == "Hello! How are you?"
    assert len(seen) == 1


async def test_translate_via_clients5_auto_source() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["sl"] == "auto"
        assert request.url.params["tl"] == "ru"
        return httpx.Response(200, json=[["Привет, как дела?", "en"]])

    translator = _translator(handler)
    try:
        result = await translator.translate("Hello, how are you?", "auto", "ru")
    finally:
        await translator.close()
    assert result == "Привет, как дела?"


async def test_translate_falls_back_to_google_single() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if str(request.url).startswith(CLIENTS5_URL):
            return httpx.Response(429, text="rate limited")
        assert str(request.url).startswith(GOOGLE_SINGLE_URL)
        assert request.url.params["client"] == "gtx"
        assert request.url.params["dt"] == "t"
        assert _form(request)["q"] == ["Good morning!"]
        return httpx.Response(
            200,
            json=[[["Доброе ", "Good ", None, None, 10], ["утро!", "morning!", None, None, 10]], None, "en"],
        )

    translator = _translator(handler)
    try:
        result = await translator.translate("Good morning!", "en", "ru")
    finally:
        await translator.close()
    assert result == "Доброе утро!"
    assert len(calls) == 2


async def test_translate_falls_back_to_mymemory_in_chunks() -> None:
    text = " ".join(f"Sentence number {i} is here." for i in range(1, 51))
    assert len(text) > 900
    mymemory_queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith(CLIENTS5_URL):
            return httpx.Response(500, text="server error")
        if str(request.url).startswith(GOOGLE_SINGLE_URL):
            return httpx.Response(429, text="rate limited")
        assert str(request.url).startswith(MYMEMORY_URL)
        query = request.url.params["q"]
        mymemory_queries.append(query)
        assert request.url.params["langpair"] == "ru|en"
        assert len(query) <= 450
        return httpx.Response(
            200,
            json={
                "responseData": {"translatedText": f"EN[{query}]"},
                "responseStatus": 200,
            },
        )

    translator = _translator(handler)
    try:
        result = await translator.translate(text, "ru", "en")
    finally:
        await translator.close()

    assert len(mymemory_queries) >= 2
    assert all(len(piece) <= 450 for piece in mymemory_queries)
    for piece in mymemory_queries:
        assert f"EN[{piece}]" in result


async def test_translate_skips_mymemory_for_auto_source_and_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert not str(request.url).startswith(MYMEMORY_URL)
        return httpx.Response(503, text="unavailable")

    translator = _translator(handler)
    try:
        with pytest.raises(TranslationError):
            await translator.translate("Hello", "auto", "ru")
    finally:
        await translator.close()


async def test_translate_raises_when_mymemory_returns_error_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith(MYMEMORY_URL):
            return httpx.Response(
                200,
                json={
                    "responseData": {"translatedText": "MYMEMORY WARNING: quota exceeded"},
                    "responseStatus": 403,
                },
            )
        return httpx.Response(429, text="rate limited")

    translator = _translator(handler)
    try:
        with pytest.raises(TranslationError):
            await translator.translate("Привет", "ru", "en")
    finally:
        await translator.close()


async def test_translate_rejects_empty_text() -> None:
    translator = _translator(lambda request: httpx.Response(200, json=["x"]))
    try:
        with pytest.raises(TranslationError):
            await translator.translate("   \n ", "ru", "en")
    finally:
        await translator.close()


async def test_translate_handles_network_error_and_bad_json() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith(CLIENTS5_URL):
            raise httpx.ConnectError("boom", request=request)
        if str(request.url).startswith(GOOGLE_SINGLE_URL):
            return httpx.Response(200, text="<html>not json</html>")
        return httpx.Response(200, json={"responseStatus": 200, "responseData": {"translatedText": "ok"}})

    translator = _translator(handler)
    try:
        assert await translator.translate("Hello", "en", "ru") == "ok"
    finally:
        await translator.close()


async def test_translate_splits_long_text_into_several_requests() -> None:
    pieces_seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith(CLIENTS5_URL):
            q = _form(request)["q"][0]
            pieces_seen.append(q)
            assert len(q) <= 4000
            return httpx.Response(200, json=[f"[{q[:10]}]"])
        return httpx.Response(500)

    long_text = " ".join(f"Предложение номер {i}." for i in range(1, 700))
    assert len(long_text) > 4000
    translator = _translator(handler)
    try:
        result = await translator.translate(long_text, "ru", "en")
    finally:
        await translator.close()

    assert len(pieces_seen) >= 2
    assert result == " ".join(f"[{piece[:10]}]" for piece in pieces_seen)


@pytest.mark.parametrize("max_chars", [50, 100, 450, 4000])
def test_split_text_keeps_all_content(max_chars: int) -> None:
    text = " ".join(f"Предложение номер {i}." for i in range(1, 300))
    chunks = _split_text(text, max_chars)
    assert " ".join(chunks) == text
    assert all(0 < len(chunk) <= max_chars for chunk in chunks)
    assert all(chunk == chunk.strip() for chunk in chunks)


def test_split_text_prefers_sentence_boundaries() -> None:
    text = "First sentence here. Second sentence here! Third one?"
    chunks = _split_text(text, 23)
    assert chunks == ["First sentence here.", "Second sentence here!", "Third one?"]


def test_split_text_hard_cuts_unbroken_text() -> None:
    chunks = _split_text("x" * 25, 10)
    assert chunks == ["x" * 10, "x" * 10, "x" * 5]


def test_split_text_rejects_non_positive_limit() -> None:
    with pytest.raises(ValueError):
        _split_text("hello", 0)


async def test_clients5_response_with_escaped_html_entities() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=json.dumps(["Tom &amp; Jerry &quot;show&quot;"]).encode())

    translator = _translator(handler)
    try:
        assert await translator.translate("Tom & Jerry", "en", "ru") == 'Tom & Jerry "show"'
    finally:
        await translator.close()
