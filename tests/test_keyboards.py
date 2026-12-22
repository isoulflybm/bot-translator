from __future__ import annotations

import math

from app.keyboards import (
    AUTO_BUTTON_LABEL,
    KIND_SOURCE,
    KIND_TARGET,
    PAGE_SIZE,
    back_to_menu_keyboard,
    language_pages_count,
    language_picker_keyboard,
    main_menu_keyboard,
)
from app.languages import AUTO_CODE, LANGUAGES, Gender
from app.storage import UserSettings
from tests.helpers import all_buttons, button_texts, callback_data_list


def test_main_menu_buttons_and_selected_gender() -> None:
    settings = UserSettings(source="ru", target="en", gender=Gender.FEMALE)
    keyboard = main_menu_keyboard(settings)
    data = callback_data_list(keyboard)
    assert data == ["lang:src:0", "lang:tgt:0", "voice:female", "voice:male", "swap", "help"]

    texts = button_texts(keyboard)
    assert "✅ 👩 Женский" in texts
    assert "👨 Мужской" in texts
    assert "✅ 👨 Мужской" not in texts

    male_keyboard = main_menu_keyboard(
        UserSettings(source="ru", target="en", gender=Gender.MALE)
    )
    male_texts = button_texts(male_keyboard)
    assert "✅ 👨 Мужской" in male_texts
    assert "👩 Женский" in male_texts


def test_back_to_menu_keyboard() -> None:
    keyboard = back_to_menu_keyboard()
    assert callback_data_list(keyboard) == ["menu"]
    assert button_texts(keyboard) == ["⬅️ В меню"]


def test_all_callback_data_fits_telegram_limit() -> None:
    settings = UserSettings()
    keyboards = [main_menu_keyboard(settings), back_to_menu_keyboard()]
    for kind in (KIND_SOURCE, KIND_TARGET):
        for page in range(language_pages_count(kind)):
            keyboards.append(language_picker_keyboard(kind, page, settings))
    for keyboard in keyboards:
        for button in all_buttons(keyboard):
            assert button.callback_data is not None
            assert len(button.callback_data.encode("utf-8")) <= 64


def test_language_pages_cover_all_languages_once() -> None:
    settings = UserSettings()
    for kind, expected_codes in (
        (KIND_SOURCE, {AUTO_CODE, *(language.code for language in LANGUAGES)}),
        (KIND_TARGET, {language.code for language in LANGUAGES}),
    ):
        pages = language_pages_count(kind)
        assert pages == math.ceil(len(expected_codes) / PAGE_SIZE)
        collected: list[str] = []
        for page in range(pages):
            keyboard = language_picker_keyboard(kind, page, settings)
            for data in callback_data_list(keyboard):
                if data.startswith(f"lang:{kind}:set:"):
                    collected.append(data.rsplit(":", 1)[1])
        assert len(collected) == len(expected_codes)
        assert set(collected) == expected_codes


def test_source_picker_starts_with_auto_and_marks_current_selection() -> None:
    settings = UserSettings(source=AUTO_CODE, target="en")
    keyboard = language_picker_keyboard(KIND_SOURCE, 0, settings)
    buttons = all_buttons(keyboard)
    data = [button.callback_data for button in buttons]
    assert data[0] == "lang:src:set:auto"
    assert buttons[0].text == f"✅ {AUTO_BUTTON_LABEL}"
    # The language marked on the page is auto, not English target.
    assert not any(
        button.text.startswith("✅") and button.callback_data == "lang:src:set:en"
        for button in buttons
    )

    target_keyboard = language_picker_keyboard(KIND_TARGET, 0, settings)
    marked = [b for b in all_buttons(target_keyboard) if b.text.startswith("✅")]
    assert len(marked) == 1
    assert marked[0].callback_data == "lang:tgt:set:en"


def test_picker_navigation_and_back_button() -> None:
    settings = UserSettings()
    first = language_picker_keyboard(KIND_SOURCE, 0, settings)
    first_data = callback_data_list(first)
    assert "lang:src:1" in first_data
    assert "lang:src:-1" not in first_data
    assert "noop" in first_data
    assert first_data[-1] == "menu"

    pages = language_pages_count(KIND_SOURCE)
    last = language_picker_keyboard(KIND_SOURCE, pages - 1, settings)
    last_data = callback_data_list(last)
    assert f"lang:src:{pages - 2}" in last_data
    assert f"lang:src:{pages}" not in last_data
    page_indicator = [b for b in all_buttons(last) if b.callback_data == "noop"]
    assert page_indicator[0].text == f"{pages}/{pages}"

    middle = language_picker_keyboard(KIND_SOURCE, 1, settings)
    middle_data = callback_data_list(middle)
    assert "lang:src:0" in middle_data
    assert "lang:src:2" in middle_data


def test_picker_clamps_out_of_range_pages() -> None:
    settings = UserSettings()
    pages = language_pages_count(KIND_SOURCE)
    too_high = callback_data_list(language_picker_keyboard(KIND_SOURCE, 999, settings))
    last_page = callback_data_list(language_picker_keyboard(KIND_SOURCE, pages - 1, settings))
    assert too_high == last_page
    negative = callback_data_list(language_picker_keyboard(KIND_SOURCE, -5, settings))
    first_page = callback_data_list(language_picker_keyboard(KIND_SOURCE, 0, settings))
    assert negative == first_page
