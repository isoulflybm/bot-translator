"""Small text helpers shared by services and UI code."""

from __future__ import annotations

import re

_WHITESPACE_RE = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """Collapse all whitespace runs (including newlines) into single spaces."""
    return _WHITESPACE_RE.sub(" ", text).strip()


def utf16_len(text: str) -> int:
    """Length in UTF-16 code units, which is what Telegram limits use."""
    return len(text.encode("utf-16-le")) // 2


def truncate_utf16(text: str, max_units: int, ellipsis: str = "…") -> str:
    """Truncate *text* so that it fits into *max_units* UTF-16 code units."""
    if max_units <= 0:
        return ""
    if utf16_len(text) <= max_units:
        return text
    ellipsis_units = utf16_len(ellipsis)
    if max_units <= ellipsis_units:
        return ellipsis[:max_units]

    budget = max_units - ellipsis_units
    result: list[str] = []
    used = 0
    for char in text:
        char_units = 2 if ord(char) > 0xFFFF else 1
        if used + char_units > budget:
            break
        result.append(char)
        used += char_units
    return "".join(result).rstrip() + ellipsis
