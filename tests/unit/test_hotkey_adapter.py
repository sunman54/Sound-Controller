"""Unit tests for shortcut parsing used by the Win32 hotkey adapter."""

from __future__ import annotations

import pytest

from soundcontroller.infrastructure.windows.hotkey_adapter import (
    _MOD_ALT,
    _MOD_CONTROL,
    _MOD_SHIFT,
    parse_hotkey,
)


def test_parse_hotkey_modifiers_and_letters() -> None:
    assert parse_hotkey("Ctrl+Alt+F11") == (_MOD_CONTROL | _MOD_ALT, 0x7A)
    assert parse_hotkey("ctrl+shift+m") == (_MOD_CONTROL | _MOD_SHIFT, ord("M"))


def test_parse_hotkey_named_keys() -> None:
    assert parse_hotkey("Win+Space")[1] == 0x20
    assert parse_hotkey("Ctrl+Media_Play_Pause")[1] == 0xB3


@pytest.mark.parametrize("sequence", ["", "A", "Ctrl+", "Ctrl+Alt+Nope", "Ctrl+A+B"])
def test_parse_hotkey_rejects_invalid(sequence: str) -> None:
    with pytest.raises(ValueError):
        parse_hotkey(sequence)
