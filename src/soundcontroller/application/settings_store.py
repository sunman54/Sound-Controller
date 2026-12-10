"""Pydantic-backed atomic JSON settings persistence."""

from __future__ import annotations

import os
from pathlib import Path

from platformdirs import user_config_dir
from pydantic import BaseModel, Field

from soundcontroller.domain.automation import AudioProfile, AutomationRule, HotkeyAction
from soundcontroller.domain.enums import DeviceKind


class AppSettings(BaseModel):
    """Persisted user configuration for SoundController."""

    schema_version: int = 2
    hidden_device_ids: set[str] = Field(default_factory=set)
    favorite_device_ids: set[str] = Field(default_factory=set)
    device_aliases: dict[str, str] = Field(default_factory=dict)
    device_kind_overrides: dict[str, DeviceKind] = Field(default_factory=dict)
    switch_all_roles: bool = False
    show_virtual_devices: bool = True
    show_system_sounds: bool = False
    group_app_sessions: bool = True

    # Automation & profiles
    profiles: list[AudioProfile] = Field(default_factory=list)
    rules: list[AutomationRule] = Field(default_factory=list)
    hotkeys: dict[str, str] = Field(default_factory=dict)
    output_cycle_device_ids: list[str] = Field(default_factory=list)

    # Presentation & lifecycle
    peak_meter_enabled: bool = True
    peak_meter_interval_ms: int = Field(default=50, ge=16, le=250)
    start_with_windows: bool = False

    def hotkey(self, action: HotkeyAction) -> str:
        """Return the configured shortcut for an action, or an empty string."""
        return self.hotkeys.get(action.value, "").strip()


class SettingsStore:
    """Loads and atomically saves AppSettings to JSON."""

    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            cfg_dir = Path(user_config_dir("SoundController", appauthor=False))
            path = cfg_dir / "settings.json"
        self._path = path

    @property
    def path(self) -> Path:
        """Return the settings file path."""
        return self._path

    def load(self) -> AppSettings:
        """Load settings from disk, returning defaults if missing or invalid."""
        if not self._path.exists():
            return AppSettings()
        try:
            raw = self._path.read_text(encoding="utf-8")
            settings = AppSettings.model_validate_json(raw)
        except Exception:
            return AppSettings()

        if settings.schema_version < AppSettings().schema_version:
            settings.schema_version = AppSettings().schema_version
            self.save(settings)
        return settings

    def save(self, settings: AppSettings) -> None:
        """Atomically write settings to disk."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._path.with_suffix(".json.tmp")
        tmp_path.write_text(settings.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp_path, self._path)
