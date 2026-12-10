"""Commands dispatched from application/UI to the audio backend worker."""

from __future__ import annotations

from dataclasses import dataclass

from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceKind


@dataclass(frozen=True, slots=True)
class RefreshSnapshotCmd:
    """Request a full enumeration refresh."""


@dataclass(frozen=True, slots=True)
class SwitchDefaultDeviceCmd:
    """Switch default endpoint for one or more roles."""

    device_id: str
    roles: tuple[AudioRole, ...]


@dataclass(frozen=True, slots=True)
class SetDeviceVolumeCmd:
    """Set master volume scalar (0.0 - 1.0) on a device."""

    device_id: str
    volume: float


@dataclass(frozen=True, slots=True)
class SetDeviceMuteCmd:
    """Mute or unmute a device."""

    device_id: str
    muted: bool


@dataclass(frozen=True, slots=True)
class SetSessionVolumeCmd:
    """Set volume scalar (0.0 - 1.0) on an audio session."""

    instance_id: str
    volume: float


@dataclass(frozen=True, slots=True)
class SetSessionMuteCmd:
    """Mute or unmute an audio session."""

    instance_id: str
    muted: bool


@dataclass(frozen=True, slots=True)
class RouteAppCmd:
    """Route a process ID to a target device (or None to reset to system default)."""

    pid: int
    flow: AudioFlow
    target_device_id: str | None
    roles: tuple[AudioRole, ...] = (AudioRole.MULTIMEDIA, AudioRole.CONSOLE)


@dataclass(frozen=True, slots=True)
class GetPeakLevelsCmd:
    """Read current device and session peak-meter values."""


@dataclass(frozen=True, slots=True)
class GetEngineInfoCmd:
    """Return diagnostics about the running audio engine."""


@dataclass(frozen=True, slots=True)
class SetKindOverridesCmd:
    """Replace the device classification override map and re-enumerate."""

    overrides: dict[str, DeviceKind]


@dataclass(frozen=True, slots=True)
class ShutdownCmd:
    """Gracefully stop the audio worker."""


AudioCommand = (
    RefreshSnapshotCmd
    | SwitchDefaultDeviceCmd
    | SetDeviceVolumeCmd
    | SetDeviceMuteCmd
    | SetSessionVolumeCmd
    | SetSessionMuteCmd
    | RouteAppCmd
    | GetPeakLevelsCmd
    | GetEngineInfoCmd
    | SetKindOverridesCmd
    | ShutdownCmd
)
