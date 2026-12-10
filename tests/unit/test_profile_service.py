"""Unit tests for profile persistence and application."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from soundcontroller.application.audio_service import AudioService
from soundcontroller.application.profile_service import ProfileService
from soundcontroller.application.settings_store import AppSettings, SettingsStore
from soundcontroller.domain.automation import AppRoute, AudioProfile
from soundcontroller.domain.commands import (
    AudioCommand,
    RouteAppCmd,
    SetDeviceVolumeCmd,
    SwitchDefaultDeviceCmd,
)
from soundcontroller.domain.enums import (
    AudioFlow,
    AudioRole,
    DeviceKind,
    DeviceState,
    SessionState,
)
from soundcontroller.domain.events import DomainEvent, SnapshotUpdated
from soundcontroller.domain.models import AudioDevice, AudioSession, AudioSnapshot


class _FakeBackend:
    def __init__(self, on_event: Callable[[DomainEvent], None]) -> None:
        self._on_event = on_event
        self.commands: list[AudioCommand] = []

    def start(self, timeout: float = 10.0) -> None:
        self._on_event(
            SnapshotUpdated(
                snapshot=AudioSnapshot(
                    devices=(
                        AudioDevice(
                            id="out-a",
                            name="Speakers",
                            flow=AudioFlow.RENDER,
                            kind=DeviceKind.PHYSICAL,
                            state=DeviceState.ACTIVE,
                            volume=0.5,
                        ),
                        AudioDevice(
                            id="out-b",
                            name="Headphones",
                            flow=AudioFlow.RENDER,
                            kind=DeviceKind.PHYSICAL,
                            state=DeviceState.ACTIVE,
                            volume=0.8,
                        ),
                    ),
                    sessions=(
                        AudioSession(
                            session_id="s1",
                            instance_id="i1",
                            pid=99,
                            process_name="background.exe",
                            executable_path="",
                            display_name="",
                            device_id="out-a",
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
        self.commands.append(command)
        return None


def _build(
    tmp_path: Path,
) -> tuple[AudioService, ProfileService, SettingsStore, list[_FakeBackend]]:
    holder: list[_FakeBackend] = []

    def factory(on_event: Callable[[DomainEvent], None]) -> _FakeBackend:
        backend = _FakeBackend(on_event)
        holder.append(backend)
        return backend

    service = AudioService(backend_factory=factory)
    service.start()
    store = SettingsStore(tmp_path / "settings.json")
    settings = AppSettings()
    return service, ProfileService(service, store, settings), store, holder


def test_profile_save_load_and_apply(tmp_path: Path) -> None:
    service, profiles, store, holder = _build(tmp_path)
    try:
        profile = AudioProfile(
            name="Meeting",
            output_device_id="out-b",
            input_device_id=None,
            roles=[AudioRole.CONSOLE, AudioRole.MULTIMEDIA],
            device_volumes={"out-b": 40},
            app_routes=[AppRoute(app="background", target_device_id="out-b")],
        )
        profiles.save(profile)

        assert store.load().profiles == [profile]
        assert profiles.get(profile.id) == profile

        warnings = profiles.apply(profile.id)
        assert warnings == []

        commands = holder[0].commands
        assert (
            SwitchDefaultDeviceCmd(
                device_id="out-b", roles=(AudioRole.CONSOLE, AudioRole.MULTIMEDIA)
            )
            in commands
        )
        assert SetDeviceVolumeCmd(device_id="out-b", volume=0.4) in commands
        assert (
            RouteAppCmd(
                pid=99,
                flow=AudioFlow.RENDER,
                target_device_id="out-b",
                roles=(AudioRole.MULTIMEDIA, AudioRole.CONSOLE),
            )
            in commands
        )
    finally:
        service.stop()


def test_unknown_profile_and_delete(tmp_path: Path) -> None:
    service, profiles, _store, _holder = _build(tmp_path)
    try:
        assert profiles.apply("missing")
        profile = AudioProfile(name="Temp")
        profiles.save(profile)
        assert profiles.delete(profile.id)
        assert profiles.get(profile.id) is None
        assert profiles.delete(profile.id) is False
    finally:
        service.stop()
