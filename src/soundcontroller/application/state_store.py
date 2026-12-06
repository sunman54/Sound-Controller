"""Thread-safe in-memory audio state cache and query helpers."""

from __future__ import annotations

import threading
from dataclasses import replace

from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceKind
from soundcontroller.domain.events import (
    DefaultDeviceChanged,
    DeviceVolumeChanged,
    DomainEvent,
    SessionCreated,
    SessionRemoved,
    SessionVolumeChanged,
    SnapshotUpdated,
)
from soundcontroller.domain.models import AudioDevice, AudioSession, AudioSnapshot


class AudioStateStore:
    """Maintains the latest AudioSnapshot and applies incremental DomainEvents."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._snapshot = AudioSnapshot()

    def get_snapshot(self) -> AudioSnapshot:
        """Return the current immutable snapshot."""
        with self._lock:
            return self._snapshot

    def apply_event(self, event: DomainEvent) -> None:
        """Update cached state from a DomainEvent."""
        with self._lock:
            if isinstance(event, SnapshotUpdated):
                self._snapshot = event.snapshot
                return

            if isinstance(event, DeviceVolumeChanged):
                devices = tuple(
                    replace(d, volume=event.volume, muted=event.muted)
                    if d.id == event.device_id
                    else d
                    for d in self._snapshot.devices
                )
                self._snapshot = replace(self._snapshot, devices=devices)
                return

            if isinstance(event, DefaultDeviceChanged):
                defaults = dict(self._snapshot.default_devices)
                defaults[(event.flow, event.role)] = event.device_id
                devices = tuple(
                    replace(
                        d,
                        default_roles=frozenset(
                            role
                            for (f, role), dev_id in defaults.items()
                            if f == d.flow and dev_id == d.id
                        ),
                    )
                    for d in self._snapshot.devices
                )
                self._snapshot = replace(
                    self._snapshot, devices=devices, default_devices=defaults
                )
                return

            if isinstance(event, SessionVolumeChanged):
                sessions = tuple(
                    replace(s, volume=event.volume, muted=event.muted)
                    if s.instance_id == event.instance_id
                    else s
                    for s in self._snapshot.sessions
                )
                self._snapshot = replace(self._snapshot, sessions=sessions)
                return

            if isinstance(event, SessionCreated):
                existing = [
                    s for s in self._snapshot.sessions if s.instance_id != event.session.instance_id
                ]
                existing.append(event.session)
                self._snapshot = replace(self._snapshot, sessions=tuple(existing))
                return

            if isinstance(event, SessionRemoved):
                sessions = tuple(
                    s for s in self._snapshot.sessions if s.instance_id != event.instance_id
                )
                self._snapshot = replace(self._snapshot, sessions=sessions)

    def list_devices(
        self,
        *,
        flow: AudioFlow | None = None,
        kind: DeviceKind | None = None,
    ) -> list[AudioDevice]:
        """Return devices filtered by flow and/or kind."""
        with self._lock:
            return [
                d
                for d in self._snapshot.devices
                if (flow is None or d.flow == flow) and (kind is None or d.kind == kind)
            ]

    def list_sessions(self, *, include_system: bool = False) -> list[AudioSession]:
        """Return active/inactive sessions, optionally including System Sounds."""
        with self._lock:
            return [
                s
                for s in self._snapshot.sessions
                if include_system or not s.is_system_sounds
            ]

    def find_device(
        self,
        query: str,
        *,
        flow: AudioFlow | None = None,
    ) -> AudioDevice | None:
        """Resolve a device by exact ID, ID suffix/substring, or case-insensitive name."""
        q = query.strip().lower()
        if not q:
            return None
        candidates = self.list_devices(flow=flow)
        for d in candidates:
            if d.id.lower() == q:
                return d
        for d in candidates:
            if d.name.lower() == q:
                return d
        for d in candidates:
            if q in d.name.lower() or q in d.id.lower():
                return d
        return None

    def find_sessions(self, query: str) -> list[AudioSession]:
        """Resolve sessions by PID, exact instance_id, process name, or label substring."""
        q = query.strip().lower()
        if not q:
            return []
        sessions = self.list_sessions(include_system=True)
        if q.isdigit():
            pid = int(q)
            by_pid = [s for s in sessions if s.pid == pid]
            if by_pid:
                return by_pid

        by_instance = [s for s in sessions if s.instance_id.lower() == q]
        if by_instance:
            return by_instance

        return [
            s
            for s in sessions
            if q in s.process_name.lower() or q in s.label.lower()
        ]

    def get_default_device(
        self,
        flow: AudioFlow,
        role: AudioRole = AudioRole.MULTIMEDIA,
    ) -> AudioDevice | None:
        """Return the current default AudioDevice for (flow, role)."""
        with self._lock:
            dev_id = self._snapshot.default_devices.get((flow, role))
            if not dev_id:
                return None
            return next((d for d in self._snapshot.devices if d.id == dev_id), None)
