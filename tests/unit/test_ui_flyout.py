"""Offscreen Qt UI smoke tests for FlyoutWindow and DeviceRow/SessionRow."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QApplication

from soundcontroller.application.audio_service import AudioService
from soundcontroller.application.settings_store import AppSettings, SettingsStore
from soundcontroller.domain.commands import AudioCommand
from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceKind, DeviceState, SessionState
from soundcontroller.domain.events import DomainEvent, SnapshotUpdated
from soundcontroller.domain.models import AudioDevice, AudioSession, AudioSnapshot
from soundcontroller.ui.flyout_window import FlyoutWindow


class _FakeUiBackend:
    def __init__(self, on_event: Callable[[DomainEvent], None]) -> None:
        self._on_event = on_event

    def start(self, timeout: float = 10.0) -> None:
        snap = AudioSnapshot(
            devices=(
                AudioDevice(
                    id="out-1",
                    name="Headphones (USB)",
                    flow=AudioFlow.RENDER,
                    kind=DeviceKind.PHYSICAL,
                    state=DeviceState.ACTIVE,
                    volume=0.5,
                    default_roles=frozenset({AudioRole.CONSOLE, AudioRole.MULTIMEDIA}),
                ),
                AudioDevice(
                    id="out-2",
                    name="Speakers (NVIDIA Broadcast)",
                    flow=AudioFlow.RENDER,
                    kind=DeviceKind.VIRTUAL,
                    state=DeviceState.ACTIVE,
                    volume=0.8,
                ),
                AudioDevice(
                    id="in-1",
                    name="Mic (USB)",
                    flow=AudioFlow.CAPTURE,
                    kind=DeviceKind.PHYSICAL,
                    state=DeviceState.ACTIVE,
                    volume=0.9,
                    default_roles=frozenset({AudioRole.CONSOLE, AudioRole.MULTIMEDIA}),
                ),
            ),
            sessions=(
                AudioSession(
                    session_id="s1",
                    instance_id="i1",
                    pid=9999,
                    process_name="spotify.exe",
                    executable_path="",
                    display_name="Spotify",
                    device_id="out-1",
                    flow=AudioFlow.RENDER,
                    state=SessionState.ACTIVE,
                    volume=0.75,
                    routed_device_id="out-2",
                ),
            ),
        )
        self._on_event(SnapshotUpdated(snapshot=snap))

    def stop(self, timeout: float = 5.0) -> None:
        pass

    def execute(self, command: AudioCommand, timeout: float = 10.0) -> Any:
        return None


def test_flyout_renders_devices_and_sessions_offscreen(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    assert app is not None

    service = AudioService(backend_factory=_FakeUiBackend)
    service.start()
    try:
        store = SettingsStore(tmp_path / "settings.json")
        settings = AppSettings()
        flyout = FlyoutWindow(
            service=service,
            settings_store=store,
            settings=settings,
            on_quit=lambda: None,
        )
        flyout.apply_snapshot(service.snapshot())
        assert len(flyout._device_rows) == 3
        assert len(flyout._session_rows) == 1

        flyout.update_device_volume("out-1", 0.3, True)
        flyout.update_session_volume("i1", 0.4, False)
        flyout.close()
    finally:
        service.stop()
