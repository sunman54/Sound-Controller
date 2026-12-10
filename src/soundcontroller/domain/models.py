"""Immutable domain models representing audio endpoints, sessions, and snapshots."""

from __future__ import annotations

from dataclasses import dataclass, field

from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceKind, DeviceState, SessionState


@dataclass(frozen=True, slots=True)
class AudioDevice:
    """Represents a Windows audio input or output endpoint."""

    id: str
    name: str
    flow: AudioFlow
    kind: DeviceKind
    state: DeviceState
    volume: float = 1.0
    muted: bool = False
    peak: float = 0.0
    default_roles: frozenset[AudioRole] = field(default_factory=frozenset)
    enumerator_name: str = ""
    driver_desc: str = ""
    interface_name: str = ""

    @property
    def is_default(self) -> bool:
        """Return True if this device is default for any role."""
        return bool(self.default_roles)

    @property
    def volume_percent(self) -> int:
        """Return master volume as an integer percentage (0-100)."""
        return round(max(0.0, min(1.0, self.volume)) * 100)


@dataclass(frozen=True, slots=True)
class AudioSession:
    """Represents an active or inactive application audio session."""

    session_id: str
    instance_id: str
    pid: int
    process_name: str
    executable_path: str
    display_name: str
    device_id: str
    flow: AudioFlow
    state: SessionState
    volume: float = 1.0
    muted: bool = False
    peak: float = 0.0
    is_system_sounds: bool = False
    routed_device_id: str | None = None
    grouping_param: str = ""

    @property
    def label(self) -> str:
        """Return the most user-friendly name for this session."""
        if self.is_system_sounds:
            return "System Sounds"
        if self.display_name and not self.display_name.startswith("@"):
            return self.display_name
        if self.process_name:
            return self.process_name.removesuffix(".exe")
        return f"PID {self.pid}"

    @property
    def volume_percent(self) -> int:
        """Return session volume as an integer percentage (0-100)."""
        return round(max(0.0, min(1.0, self.volume)) * 100)


@dataclass(frozen=True, slots=True)
class AudioSnapshot:
    """Point-in-time view of all audio devices, sessions, and default endpoints."""

    devices: tuple[AudioDevice, ...] = ()
    sessions: tuple[AudioSession, ...] = ()
    default_devices: dict[tuple[AudioFlow, AudioRole], str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PeakLevels:
    """Live peak-meter readings keyed by device ID and session instance ID."""

    devices: dict[str, float] = field(default_factory=dict)
    sessions: dict[str, float] = field(default_factory=dict)
