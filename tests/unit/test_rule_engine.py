"""Unit tests for event-driven automation rules."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from soundcontroller.application.audio_service import AudioService
from soundcontroller.application.rule_engine import ImmediateActionRunner, RuleEngine
from soundcontroller.application.settings_store import AppSettings
from soundcontroller.domain.automation import AutomationRule, RuleTrigger
from soundcontroller.domain.commands import (
    AudioCommand,
    RouteAppCmd,
    SwitchDefaultDeviceCmd,
)
from soundcontroller.domain.enums import (
    AudioFlow,
    AudioRole,
    DeviceKind,
    DeviceState,
    SessionState,
)
from soundcontroller.domain.events import (
    DeviceStateChanged,
    DomainEvent,
    SessionCreated,
    SnapshotUpdated,
)
from soundcontroller.domain.models import AudioDevice, AudioSession, AudioSnapshot


class _FakeBackend:
    def __init__(self, on_event: Callable[[DomainEvent], None]) -> None:
        self._on_event = on_event
        self.commands: list[AudioCommand] = []

    def start(self, timeout: float = 10.0) -> None:
        self._on_event(SnapshotUpdated(snapshot=_snapshot()))

    def stop(self, timeout: float = 5.0) -> None:
        pass

    def execute(self, command: AudioCommand, timeout: float = 10.0) -> Any:
        self.commands.append(command)
        return None


def _snapshot() -> AudioSnapshot:
    return AudioSnapshot(
        devices=(
            AudioDevice(
                id="out-a",
                name="Speakers",
                flow=AudioFlow.RENDER,
                kind=DeviceKind.PHYSICAL,
                state=DeviceState.ACTIVE,
                default_roles=frozenset({AudioRole.MULTIMEDIA, AudioRole.CONSOLE}),
            ),
            AudioDevice(
                id="out-b",
                name="VoiceMeeter Aux",
                flow=AudioFlow.RENDER,
                kind=DeviceKind.VIRTUAL,
                state=DeviceState.ACTIVE,
            ),
            AudioDevice(
                id="mic",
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
                pid=1234,
                process_name="discord.exe",
                executable_path="C:/Discord/discord.exe",
                display_name="Discord",
                device_id="out-a",
                flow=AudioFlow.RENDER,
                state=SessionState.ACTIVE,
            ),
        ),
    )


def _build() -> tuple[AudioService, _FakeBackend, AppSettings, RuleEngine]:
    holder: list[_FakeBackend] = []

    def factory(on_event: Callable[[DomainEvent], None]) -> _FakeBackend:
        backend = _FakeBackend(on_event)
        holder.append(backend)
        return backend

    service = AudioService(backend_factory=factory)
    service.start()
    settings = AppSettings()
    engine = RuleEngine(
        service,
        settings,
        runner=ImmediateActionRunner(),
        cooldown_seconds=0.0,
    )
    return service, holder[0], settings, engine


def test_app_rule_routes_matching_new_session() -> None:
    service, backend, settings, engine = _build()
    try:
        settings.rules.append(
            AutomationRule(
                name="Discord",
                trigger=RuleTrigger.APP_STARTED,
                match="discord",
                target_device_id="out-b",
            )
        )
        session = service.snapshot().sessions[0]
        engine.handle_event(SessionCreated(session=session))

        routes = [cmd for cmd in backend.commands if isinstance(cmd, RouteAppCmd)]
        assert routes == [
            RouteAppCmd(
                pid=1234,
                flow=AudioFlow.RENDER,
                target_device_id="out-b",
                roles=(AudioRole.MULTIMEDIA, AudioRole.CONSOLE),
            )
        ]
    finally:
        service.stop()


def test_device_rule_promotes_connected_device() -> None:
    service, backend, settings, engine = _build()
    try:
        settings.rules.append(
            AutomationRule(
                name="Promote VoiceMeeter",
                trigger=RuleTrigger.DEVICE_CONNECTED,
                match="voicemeeter",
                roles=[AudioRole.MULTIMEDIA, AudioRole.CONSOLE],
            )
        )
        engine.handle_event(DeviceStateChanged(device_id="out-b", state=DeviceState.ACTIVE))

        switches = [cmd for cmd in backend.commands if isinstance(cmd, SwitchDefaultDeviceCmd)]
        assert switches == [
            SwitchDefaultDeviceCmd(
                device_id="out-b",
                roles=(AudioRole.MULTIMEDIA, AudioRole.CONSOLE),
            )
        ]
    finally:
        service.stop()


def test_disabled_rule_does_nothing() -> None:
    service, backend, settings, engine = _build()
    try:
        settings.rules.append(
            AutomationRule(
                name="Discord",
                enabled=False,
                trigger=RuleTrigger.APP_STARTED,
                match="discord",
                target_device_id="out-b",
            )
        )
        engine.handle_event(SessionCreated(session=service.snapshot().sessions[0]))
        assert not [c for c in backend.commands if isinstance(c, RouteAppCmd)]
    finally:
        service.stop()
