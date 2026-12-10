"""High-level application service coordinating audio commands and state updates."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any, Protocol

from soundcontroller.application.state_store import AudioStateStore
from soundcontroller.domain.commands import (
    AudioCommand,
    GetEngineInfoCmd,
    GetPeakLevelsCmd,
    RefreshSnapshotCmd,
    RouteAppCmd,
    SetDeviceMuteCmd,
    SetDeviceVolumeCmd,
    SetKindOverridesCmd,
    SetSessionMuteCmd,
    SetSessionVolumeCmd,
    SwitchDefaultDeviceCmd,
)
from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceKind
from soundcontroller.domain.events import DomainEvent
from soundcontroller.domain.exceptions import DeviceNotFoundError, SessionNotFoundError
from soundcontroller.domain.models import AudioDevice, AudioSession, AudioSnapshot, PeakLevels

logger = logging.getLogger("soundcontroller.application.service")


class AudioBackend(Protocol):
    """Protocol implemented by the COM worker or test fakes."""

    def start(self, timeout: float = 10.0) -> None: ...
    def stop(self, timeout: float = 5.0) -> None: ...
    def execute(self, command: AudioCommand, timeout: float = 10.0) -> Any: ...


class AudioService:
    """Application facade for device switching, volume control, and per-app routing."""

    def __init__(
        self,
        backend_factory: Callable[[Callable[[DomainEvent], None]], AudioBackend],
    ) -> None:
        self._store = AudioStateStore()
        self._listeners: list[Callable[[DomainEvent], None]] = []
        self._listeners_lock = threading.Lock()
        self._backend = backend_factory(self._handle_backend_event)

    def _handle_backend_event(self, event: DomainEvent) -> None:
        self._store.apply_event(event)
        with self._listeners_lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception as exc:
                logger.exception("Event listener raised error: %s", exc)

    def start(self) -> None:
        """Start the underlying audio backend."""
        self._backend.start()

    def stop(self) -> None:
        """Stop the underlying audio backend."""
        self._backend.stop()

    def subscribe(self, listener: Callable[[DomainEvent], None]) -> Callable[[], None]:
        """Register an event listener and return an unsubscribe callback."""
        with self._listeners_lock:
            self._listeners.append(listener)

        def _unsubscribe() -> None:
            with self._listeners_lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return _unsubscribe

    def refresh(self) -> AudioSnapshot:
        """Force a fresh enumeration of all devices and sessions."""
        self._backend.execute(RefreshSnapshotCmd())
        return self._store.get_snapshot()

    def snapshot(self) -> AudioSnapshot:
        """Return the current cached AudioSnapshot."""
        return self._store.get_snapshot()

    def get_peaks(self, timeout: float = 2.0) -> PeakLevels:
        """Read live peak-meter values from the audio engine."""
        result = self._backend.execute(GetPeakLevelsCmd(), timeout=timeout)
        return result if isinstance(result, PeakLevels) else PeakLevels()

    def engine_info(self) -> dict[str, object]:
        """Return diagnostics reported by the audio engine."""
        result = self._backend.execute(GetEngineInfoCmd())
        return result if isinstance(result, dict) else {}

    def set_kind_overrides(self, overrides: dict[str, DeviceKind]) -> None:
        """Apply device classification overrides and refresh the snapshot."""
        self._backend.execute(SetKindOverridesCmd(overrides=dict(overrides)))

    def list_devices(
        self,
        *,
        flow: AudioFlow | None = None,
        kind: DeviceKind | None = None,
    ) -> list[AudioDevice]:
        """List devices from the current state."""
        return self._store.list_devices(flow=flow, kind=kind)

    def list_sessions(self, *, include_system: bool = False) -> list[AudioSession]:
        """List audio sessions from the current state."""
        return self._store.list_sessions(include_system=include_system)

    def resolve_device(self, query: str, *, flow: AudioFlow | None = None) -> AudioDevice:
        """Find a device by ID or name substring, raising DeviceNotFoundError if missing."""
        dev = self._store.find_device(query, flow=flow)
        if dev is None:
            raise DeviceNotFoundError(f"No audio device matching {query!r}")
        return dev

    def resolve_sessions(self, query: str) -> list[AudioSession]:
        """Find sessions by PID, instance_id, or app name, raising SessionNotFoundError if empty."""
        matches = self._store.find_sessions(query)
        if not matches:
            raise SessionNotFoundError(f"No audio session matching {query!r}")
        return matches

    def switch_default_device(
        self,
        device_id_or_query: str,
        *,
        flow: AudioFlow | None = None,
        roles: tuple[AudioRole, ...] = (AudioRole.CONSOLE, AudioRole.MULTIMEDIA),
    ) -> AudioDevice:
        """Switch the default audio endpoint for the given roles."""
        device = self.resolve_device(device_id_or_query, flow=flow)
        self._backend.execute(SwitchDefaultDeviceCmd(device_id=device.id, roles=roles))
        return device

    def set_device_volume(
        self,
        device_id_or_query: str,
        volume_percent: float,
        *,
        flow: AudioFlow | None = None,
    ) -> AudioDevice:
        """Set device master volume (0-100)."""
        device = self.resolve_device(device_id_or_query, flow=flow)
        scalar = max(0.0, min(1.0, volume_percent / 100.0))
        self._backend.execute(SetDeviceVolumeCmd(device_id=device.id, volume=scalar))
        return device

    def set_device_mute(
        self,
        device_id_or_query: str,
        muted: bool,
        *,
        flow: AudioFlow | None = None,
    ) -> AudioDevice:
        """Mute or unmute an audio device."""
        device = self.resolve_device(device_id_or_query, flow=flow)
        self._backend.execute(SetDeviceMuteCmd(device_id=device.id, muted=muted))
        return device

    def set_app_volume(self, app_query: str, volume_percent: float) -> list[AudioSession]:
        """Set volume (0-100) for all sessions matching app_query."""
        sessions = self.resolve_sessions(app_query)
        scalar = max(0.0, min(1.0, volume_percent / 100.0))
        for sess in sessions:
            self._backend.execute(SetSessionVolumeCmd(instance_id=sess.instance_id, volume=scalar))
        return sessions

    def set_app_mute(self, app_query: str, muted: bool) -> list[AudioSession]:
        """Mute or unmute all sessions matching app_query."""
        sessions = self.resolve_sessions(app_query)
        for sess in sessions:
            self._backend.execute(SetSessionMuteCmd(instance_id=sess.instance_id, muted=muted))
        return sessions

    def route_app(
        self,
        app_query: str,
        target_device_query: str | None,
        *,
        flow: AudioFlow = AudioFlow.RENDER,
        roles: tuple[AudioRole, ...] = (AudioRole.MULTIMEDIA, AudioRole.CONSOLE),
    ) -> tuple[list[int], AudioDevice | None]:
        """Route matching application PIDs to target_device_query, or None for system default."""
        sessions = self.resolve_sessions(app_query)
        pids = sorted({s.pid for s in sessions if s.pid > 0})
        if not pids:
            raise SessionNotFoundError(
                f"Matched sessions for {app_query!r} have no routable process ID."
            )

        target_dev: AudioDevice | None = None
        target_id: str | None = None
        if target_device_query is not None and target_device_query.lower() != "default":
            target_dev = self.resolve_device(target_device_query, flow=flow)
            target_id = target_dev.id

        for pid in pids:
            self._backend.execute(
                RouteAppCmd(
                    pid=pid,
                    flow=flow,
                    target_device_id=target_id,
                    roles=roles,
                )
            )
        return pids, target_dev
