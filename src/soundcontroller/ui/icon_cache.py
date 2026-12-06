"""Application icon extraction and caching via QFileIconProvider."""

from __future__ import annotations

from PySide6.QtCore import QFileInfo
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFileIconProvider


class AppIconCache:
    """Extracts and caches native Windows icons from executable paths."""

    def __init__(self) -> None:
        self._provider = QFileIconProvider()
        self._cache: dict[str, QIcon] = {}

    def get_icon(self, executable_path: str) -> QIcon:
        """Return a QIcon for the given executable path, or an empty QIcon if unavailable."""
        if not executable_path:
            return QIcon()
        cached = self._cache.get(executable_path)
        if cached is not None:
            return cached
        info = QFileInfo(executable_path)
        icon = self._provider.icon(info) if info.exists() else QIcon()
        self._cache[executable_path] = icon
        return icon
