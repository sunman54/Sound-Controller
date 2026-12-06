"""Unit tests for SettingsStore."""

from __future__ import annotations

from pathlib import Path

from soundcontroller.application.settings_store import AppSettings, SettingsStore
from soundcontroller.domain.enums import DeviceKind


def test_settings_load_defaults_when_missing(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.json")
    cfg = store.load()
    assert cfg.schema_version == 1
    assert cfg.show_virtual_devices is True
    assert cfg.hidden_device_ids == set()


def test_settings_roundtrip_and_corrupt_fallback(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "settings.json"
    store = SettingsStore(path)
    original = AppSettings(
        hidden_device_ids={"dev-hidden"},
        favorite_device_ids={"dev-fav"},
        device_aliases={"dev-fav": "Main Headphones"},
        device_kind_overrides={"dev-x": DeviceKind.VIRTUAL},
        switch_all_roles=True,
        show_virtual_devices=False,
    )
    store.save(original)

    loaded = store.load()
    assert loaded == original

    # Corrupt JSON should gracefully return defaults
    path.write_text("{not-valid-json", encoding="utf-8")
    fallback = store.load()
    assert fallback == AppSettings()
