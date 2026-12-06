"""Domain events emitted by the audio engine."""

from __future__ import annotations

from dataclasses import dataclass

from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceState
from soundcontroller.domain.models import AudioSession, AudioSnapshot


@dataclass(frozen=True, slots=True)
class SnapshotUpdated:
    """Full state refresh completed."""

    snapshot: AudioSnapshot


@dataclass(frozen=True, slots=True)
class DeviceAdded:
    """A new audio endpoint appeared."""

    device_id: str


@dataclass(frozen=True, slots=True)
class DeviceRemoved:
    """An audio endpoint was removed."""

    device_id: str


@dataclass(frozen=True, slots=True)
class DeviceStateChanged:
    """An audio endpoint's state changed (e.g., active/unplugged/disabled)."""

    device_id: str
    state: DeviceState


@dataclass(frozen=True, slots=True)
class DeviceVolumeChanged:
    """Master volume or mute state of a device changed."""

    device_id: str
    volume: float
    muted: bool


@dataclass(frozen=True, slots=True)
class DefaultDeviceChanged:
    """Default endpoint changed for a given (flow, role)."""

    flow: AudioFlow
    role: AudioRole
    device_id: str


@dataclass(frozen=True, slots=True)
class SessionCreated:
    """A new application audio session was created."""

    session: AudioSession


@dataclass(frozen=True, slots=True)
class SessionRemoved:
    """An application audio session expired or disconnected."""

    instance_id: str


@dataclass(frozen=True, slots=True)
class SessionVolumeChanged:
    """Application session volume or mute state changed."""

    instance_id: str
    volume: float
    muted: bool


@dataclass(frozen=True, slots=True)
class EngineError:
    """Non-fatal background engine error."""

    message: str


DomainEvent = (
    SnapshotUpdated
    | DeviceAdded
    | DeviceRemoved
    | DeviceStateChanged
    | DeviceVolumeChanged
    | DefaultDeviceChanged
    | SessionCreated
    | SessionRemoved
    | SessionVolumeChanged
    | EngineError
)
