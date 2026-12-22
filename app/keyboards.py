"""Inline keyboards for the bot menu and language pickers."""

from __future__ import annotations

import math

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.languages import AUTO_CODE, LANGUAGES, Gender, Language
from app.storage import UserSettings

PAGE_SIZE = 12
KIND_SOURCE = "src"
KIND_TARGET = "tgt"

AUTO_BUTTON_LABEL = "🌐 Авто (определить язык)"


def main_menu_keyboard(settings: UserSettings) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="🌐 Язык оригинала", callback_data="lang:src:0"),
            InlineKeyboardButton(text="🎯 Язык перевода", callback_data="lang:tgt:0"),
        ],
        [
            InlineKeyboardButton(
                text=_gender_button_label(Gender.FEMALE, settings.gender),
                callback_data="voice:female",
            ),
            InlineKeyboardButton(
                text=_gender_button_label(Gender.MALE, settings.gender),
                callback_data="voice:male",
            ),
        ],
        [
            InlineKeyboardButton(text="🔄 Поменять языки", callback_data="swap"),
            InlineKeyboardButton(text="ℹ️ Помощь", callback_data="help"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_to_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")]]
    )


def language_pages_count(kind: str) -> int:
    return max(1, math.ceil(len(_language_items(kind)) / PAGE_SIZE))


def language_picker_keyboard(kind: str, page: int, settings: UserSettings) -> InlineKeyboardMarkup:
    items = _language_items(kind)
    pages = max(1, math.ceil(len(items) / PAGE_SIZE))
    page = max(0, min(page, pages - 1))
    start = page * PAGE_SIZE
    selected_code = settings.source if kind == KIND_SOURCE else settings.target

    rows: list[list[InlineKeyboardButton]] = []
    page_items = items[start : start + PAGE_SIZE]
    for index in range(0, len(page_items), 2):
        row: list[InlineKeyboardButton] = []
        for item in page_items[index : index + 2]:
            code = AUTO_CODE if item is None else item.code
            label = AUTO_BUTTON_LABEL if item is None else item.label
            if code == selected_code:
                label = f"✅ {label}"
            row.append(
                InlineKeyboardButton(
                    text=label,
                    callback_data=f"lang:{kind}:set:{code}",
                )
            )
        rows.append(row)

    navigation: list[InlineKeyboardButton] = []
    if page > 0:
        navigation.append(
            InlineKeyboardButton(text="⬅️", callback_data=f"lang:{kind}:{page - 1}")
        )
    navigation.append(InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data="noop"))
    if page < pages - 1:
        navigation.append(
            InlineKeyboardButton(text="➡️", callback_data=f"lang:{kind}:{page + 1}")
        )
    rows.append(navigation)
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _gender_button_label(gender: Gender, selected: Gender) -> str:
    prefix = "✅ " if gender is selected else ""
    return f"{prefix}{gender.title}"


def _language_items(kind: str) -> list[Language | None]:
    if kind == KIND_SOURCE:
        # None is a sentinel for automatic language detection.
        return [None, *LANGUAGES]
    if kind == KIND_TARGET:
        return list(LANGUAGES)
    raise ValueError(f"Unknown language picker kind: {kind!r}")
