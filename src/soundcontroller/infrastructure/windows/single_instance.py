"""Win32 named-mutex single-instance guard."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

_ERROR_ALREADY_EXISTS = 183


class SingleInstanceGuard:
    """Prevents multiple GUI instances from running simultaneously."""

    def __init__(self, mutex_name: str = "Local\\SoundController.SingleInstance") -> None:
        self._mutex_name = mutex_name
        self._handle: wintypes.HANDLE | None = None

    def acquire(self) -> bool:
        """Acquire the named mutex. Returns False if another instance is already running."""
        kernel32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, self._mutex_name)
        last_err = ctypes.get_last_error()
        if not handle:
            return False
        if last_err == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        """Release the named mutex if held."""
        if self._handle:
            kernel32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)
            kernel32.CloseHandle(self._handle)
            self._handle = None
