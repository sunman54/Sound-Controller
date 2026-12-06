"""Unit tests for AudioService using a fake AudioBackend."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from soundcontroller.application.audio_service import AudioService
from soundcontroller.domain.commands import (
    AudioCommand,
    RouteAppCmd,
    SetDeviceMuteCmd,
    SetDeviceVolumeCmd,
    SetSessionMuteCmd,
    SetSessionVolumeCmd,
    SwitchDefaultDeviceCmd,
)
from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceKind, DeviceState, SessionState
from soundcontroller.domain.events import DomainEvent, SnapshotUpdated
from soundcontroller.domain.exceptions import DeviceNotFoundError, SessionNotFoundError
from soundcontroller.domain.models import AudioDevice, AudioSession, AudioSnapshot


class _FakeBackend:
    def __init__(self, on_event: Callable[[DomainEvent], None]) -> None:
        self._on_event = on_event
        self.commands: list[AudioCommand] = []
        self.started = False
        self.stopped = False

    def start(self, timeout: float = 10.0) -> None:
        self.started = True
        snap = AudioSnapshot(
            devices=(
                AudioDevice(
                    id="d1",
                    name="Headphones",
                    flow=AudioFlow.RENDER,
                    kind=DeviceKind.PHYSICAL,
                    state=DeviceState.ACTIVE,
                ),
                AudioDevice(
                    id="d2",
                    name="Speakers",
                    flow=AudioFlow.RENDER,
                    kind=DeviceKind.PHYSICAL,
                    state=DeviceState.ACTIVE,
                ),
            ),
            sessions=(
                AudioSession(
                    session_id="s1",
                    instance_id="i1",
                    pid=4242,
                    process_name="discord.exe",
                    executable_path="",
                    display_name="Discord",
                    device_id="d1",
                    flow=AudioFlow.RENDER,
                    state=SessionState.ACTIVE,
                ),
            ),
        )
        self._on_event(SnapshotUpdated(snapshot=snap))

    def stop(self, timeout: float = 5.0) -> None:
        self.stopped = True

    def execute(self, command: AudioCommand, timeout: float = 10.0) -> Any:
        self.commands.append(command)
        return None


def test_audio_service_commands() -> None:
    holder: list[_FakeBackend] = []

    def factory(on_event: Callable[[DomainEvent], None]) -> _FakeBackend:
        backend = _FakeBackend(on_event)
        holder.append(backend)
        return backend

    svc = AudioService(backend_factory=factory)
    svc.start()
    backend = holder[0]
    assert backend.started

    svc.switch_default_device("Speakers", roles=(AudioRole.MULTIMEDIA,))
    assert len(backend.commands) == 1
    assert backend.commands[0] == SwitchDefaultDeviceCmd(
        device_id="d2", roles=(AudioRole.MULTIMEDIA,)
    )

    # Volume should clamp between 0.0 and 1.0
    svc.set_device_volume("Headphones", 150)
    assert backend.commands[1] == SetDeviceVolumeCmd(device_id="d1", volume=1.0)

    svc.set_device_mute("Headphones", True)
    assert backend.commands[2] == SetDeviceMuteCmd(device_id="d1", muted=True)

    svc.set_app_volume("discord", 35)
    assert backend.commands[3] == SetSessionVolumeCmd(instance_id="i1", volume=0.35)

    svc.set_app_mute("4242", True)
    assert backend.commands[4] == SetSessionMuteCmd(instance_id="i1", muted=True)

    pids, target = svc.route_app("discord", "Speakers")
    assert pids == [4242]
    assert target is not None and target.id == "d2"
    assert backend.commands[5] == RouteAppCmd(
        pid=4242,
        flow=AudioFlow.RENDER,
        target_device_id="d2",
        roles=(AudioRole.MULTIMEDIA, AudioRole.CONSOLE),
    )

    pids_reset, target_reset = svc.route_app("discord", "default")
    assert pids_reset == [4242]
    assert target_reset is None
    assert backend.commands[6] == RouteAppCmd(
        pid=4242,
        flow=AudioFlow.RENDER,
        target_device_id=None,
        roles=(AudioRole.MULTIMEDIA, AudioRole.CONSOLE),
    )

    svc.stop()
    assert backend.stopped


def test_audio_service_not_found_errors() -> None:
    svc = AudioService(backend_factory=_FakeBackend)
    svc.start()
    with pytest.raises(DeviceNotFoundError):
        svc.switch_default_device("NonExistentDevice")
    with pytest.raises(SessionNotFoundError):
        svc.set_app_volume("NonExistentApp", 50)
    svc.stop()
