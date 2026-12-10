"""Win32 RegisterHotKey bridge for global, anti-cheat friendly shortcuts."""

from __future__ import annotations

import ctypes
from collections.abc import Callable, Mapping
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QByteArray, QCoreApplication, QObject

from soundcontroller.domain.automation import HotkeyAction

_MOD_CONTROL = 0x0002
_MOD_ALT = 0x0001
_MOD_SHIFT = 0x0004
_MOD_WIN = 0x0008
_MOD_NOREPEAT = 0x4000
_WM_HOTKEY = 0x0312
_FIRST_ID = 0x5343

_MODIFIER_NAMES: dict[str, int] = {
    "ctrl": _MOD_CONTROL,
    "control": _MOD_CONTROL,
    "alt": _MOD_ALT,
    "option": _MOD_ALT,
    "shift": _MOD_SHIFT,
    "win": _MOD_WIN,
    "windows": _MOD_WIN,
    "meta": _MOD_WIN,
    "super": _MOD_WIN,
}

_VK_NAMES: dict[str, int] = {
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "insert": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "pause": 0x13,
    "printscreen": 0x2C,
    "media_next": 0xB0,
    "media_prev": 0xB1,
    "media_stop": 0xB2,
    "media_play_pause": 0xB3,
    "volume_mute": 0xAD,
    "volume_down": 0xAE,
    "volume_up": 0xAF,
}

DEFAULT_HOTKEY_HELP = "Örn: Ctrl+Alt+F11, Ctrl+Shift+M, Win+Alt+Q"


def parse_hotkey(sequence: str) -> tuple[int, int]:
    """Parse a shortcut string into (Win32 modifiers, virtual-key code)."""
    cleaned = sequence.strip()
    if not cleaned:
        raise ValueError("Boş kısayol")

    modifiers = 0
    virtual_key: int | None = None
    for raw_part in cleaned.replace(" ", "").split("+"):
        part = raw_part.strip().lower()
        if not part:
            continue
        if part in _MODIFIER_NAMES:
            modifiers |= _MODIFIER_NAMES[part]
            continue
        if virtual_key is not None:
            raise ValueError(f"Birden fazla anahtar: {sequence!r}")
        if part in _VK_NAMES:
            virtual_key = _VK_NAMES[part]
        elif len(part) == 1 and part.isalnum():
            virtual_key = ord(part.upper())
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            virtual_key = 0x70 + int(part[1:]) - 1
        else:
            raise ValueError(f"Bilinmeyen tuş: {raw_part!r}")

    if virtual_key is None:
        raise ValueError(f"Kısayolda anahtar yok: {sequence!r}")
    if modifiers == 0:
        raise ValueError("Kısayolda en az bir değiştirici (Ctrl/Alt/Shift/Win) olmalı")
    return modifiers, virtual_key


class _NativeHotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callbacks: Mapping[int, Callable[[], None]]) -> None:
        super().__init__()
        self._callbacks = dict(callbacks)

    def nativeEventFilter(
        self,
        eventType: QByteArray | bytes | bytearray | memoryview,
        message: int,
    ) -> object:
        if isinstance(eventType, QByteArray):
            name = bytes(eventType.data())
        elif isinstance(eventType, memoryview):
            name = eventType.tobytes()
        else:
            name = bytes(eventType)
        if b"windows_generic_MSG" not in name and b"windows_dispatcher_MSG" not in name:
            return False

        msg = wintypes.MSG.from_address(int(message))
        if msg.message != _WM_HOTKEY:
            return False

        callback = self._callbacks.get(int(msg.wParam))
        if callback is None:
            return False
        try:
            callback()
        except Exception:
            import logging

            logging.getLogger("soundcontroller.windows.hotkeys").exception("Hotkey callback failed")
        return True


class GlobalHotkeyManager(QObject):
    """Registers global shortcuts and dispatches them from the Qt event loop."""

    def __init__(
        self,
        callbacks: Mapping[HotkeyAction, Callable[[], None]],
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._callbacks = {action.value: callback for action, callback in callbacks.items()}
        self._registered: dict[int, str] = {}
        self._filter: _NativeHotkeyFilter | None = None
        self._user32 = ctypes.WinDLL("user32.dll", use_last_error=True)
        self._user32.RegisterHotKey.argtypes = [
            wintypes.HWND,
            ctypes.c_int,
            wintypes.UINT,
            wintypes.UINT,
        ]
        self._user32.RegisterHotKey.restype = wintypes.BOOL
        self._user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        self._user32.UnregisterHotKey.restype = wintypes.BOOL
        self._app = QCoreApplication.instance()

    @property
    def registered_actions(self) -> set[str]:
        """Return action names whose shortcuts registered successfully."""
        return set(self._registered.values())

    def rebind(self, hotkeys: Mapping[str, str]) -> list[str]:
        """Unregister everything and register the given action -> shortcut map."""
        self.unregister_all()
        errors: list[str] = []
        filter_callbacks: dict[int, Callable[[], None]] = {}
        next_id = _FIRST_ID

        for action_name, sequence in hotkeys.items():
            callback = self._callbacks.get(action_name)
            if callback is None or not sequence.strip():
                continue
            try:
                modifiers, virtual_key = parse_hotkey(sequence)
            except ValueError as exc:
                errors.append(f"{action_name}: {exc}")
                continue

            hotkey_id = next_id
            next_id += 1
            ok = self._user32.RegisterHotKey(
                None, hotkey_id, modifiers | _MOD_NOREPEAT, virtual_key
            )
            if not ok:
                errors.append(
                    f"{action_name}: {sequence!r} kaydedilemedi "
                    "(başka uygulama kullanıyor olabilir)"
                )
                continue

            self._registered[hotkey_id] = action_name
            filter_callbacks[hotkey_id] = callback

        if filter_callbacks and self._app is not None:
            self._filter = _NativeHotkeyFilter(filter_callbacks)
            self._app.installNativeEventFilter(self._filter)
        return errors

    def unregister_all(self) -> None:
        """Release all registered shortcuts and remove the native event filter."""
        for hotkey_id in list(self._registered):
            self._user32.UnregisterHotKey(None, hotkey_id)
        self._registered.clear()

        if self._filter is not None and self._app is not None:
            self._app.removeNativeEventFilter(self._filter)
        self._filter = None
