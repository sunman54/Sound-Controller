"""Offscreen smoke tests for the settings/main window and peak meter widget."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QApplication

from soundcontroller.application.audio_service import AudioService
from soundcontroller.application.controller import AppController
from soundcontroller.application.settings_store import AppSettings, SettingsStore
from soundcontroller.domain.automation import AudioProfile, AutomationRule, RuleTrigger
from soundcontroller.domain.commands import AudioCommand
from soundcontroller.domain.enums import (
    AudioFlow,
    AudioRole,
    DeviceKind,
    DeviceState,
    SessionState,
)
from soundcontroller.domain.events import DomainEvent, SnapshotUpdated
from soundcontroller.domain.models import AudioDevice, AudioSession, AudioSnapshot
from soundcontroller.ui.main_window import MainWindow
from soundcontroller.ui.widgets.peak_meter import PeakMeter


class _FakeBackend:
    def __init__(self, on_event: Callable[[DomainEvent], None]) -> None:
        self._on_event = on_event

    def start(self, timeout: float = 10.0) -> None:
        self._on_event(
            SnapshotUpdated(
                snapshot=AudioSnapshot(
                    devices=(
                        AudioDevice(
                            id="out-1",
                            name="Speakers",
                            flow=AudioFlow.RENDER,
                            kind=DeviceKind.PHYSICAL,
                            state=DeviceState.ACTIVE,
                            default_roles=frozenset({AudioRole.CONSOLE, AudioRole.MULTIMEDIA}),
                        ),
                        AudioDevice(
                            id="mic-1",
                            name="USB Mic",
                            flow=AudioFlow.CAPTURE,
                            kind=DeviceKind.PHYSICAL,
                            state=DeviceState.ACTIVE,
                        ),
                    ),
                    sessions=(
                        AudioSession(
                            session_id="s1",
                            instance_id="i1",
                            pid=1,
                            process_name="app.exe",
                            executable_path="",
                            display_name="",
                            device_id="out-1",
                            flow=AudioFlow.RENDER,
                            state=SessionState.ACTIVE,
                        ),
                    ),
                )
            )
        )

    def stop(self, timeout: float = 5.0) -> None:
        pass

    def execute(self, command: AudioCommand, timeout: float = 10.0) -> Any:
        return None


def test_main_window_populates_and_saves(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    assert app is not None

    service = AudioService(backend_factory=_FakeBackend)
    service.start()
    settings = AppSettings(
        profiles=[AudioProfile(name="Meeting")],
        rules=[
            AutomationRule(
                name="Discord",
                trigger=RuleTrigger.APP_STARTED,
                match="discord",
            )
        ],
    )
    store = SettingsStore(tmp_path / "settings.json")
    controller = AppController(service, store, settings)
    rebinds: list[int] = []

    window = MainWindow(
        controller,
        rebind_hotkeys=lambda: rebinds.append(1) or [],
    )
    try:
        window.refresh_all()
        assert window._device_table.rowCount() == 2
        assert window._profile_list.count() == 1
        assert window._rule_list.count() == 1

        window._save_devices()
        saved = store.load()
        assert saved.schema_version == 2
        assert saved.device_kind_overrides == {}

        window._hotkey_edits[next(iter(window._hotkey_edits))].setText("Ctrl+Alt+F11")
        window._save_hotkeys()
        assert rebinds == [1]
        assert store.load().hotkeys
    finally:
        window.close()
        service.stop()


def test_peak_meter_accepts_levels() -> None:
    app = QApplication.instance() or QApplication([])
    assert app is not None
    meter = PeakMeter()
    meter.set_level(0.7)
    assert meter.level == 0.7
    meter.resize(120, 6)
    pixmap = meter.grab()
    assert not pixmap.isNull()
    meter.deleteLater()
