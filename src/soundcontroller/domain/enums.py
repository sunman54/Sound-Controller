"""Domain enumerations for audio flows, roles, states, and device kinds."""

from __future__ import annotations

from enum import IntEnum, StrEnum


class AudioFlow(StrEnum):
    """Direction of an audio endpoint."""

    RENDER = "render"
    CAPTURE = "capture"


class AudioRole(StrEnum):
    """Windows audio endpoint role."""

    CONSOLE = "console"
    MULTIMEDIA = "multimedia"
    COMMUNICATIONS = "communications"


class DeviceKind(StrEnum):
    """Hardware vs virtual classification for an audio endpoint."""

    PHYSICAL = "physical"
    VIRTUAL = "virtual"
    BLUETOOTH = "bluetooth"
    UNKNOWN = "unknown"


class DeviceState(IntEnum):
    """Windows MMDevice state flags."""

    ACTIVE = 0x1
    DISABLED = 0x2
    NOT_PRESENT = 0x4
    UNPLUGGED = 0x8


class SessionState(IntEnum):
    """Audio session activity state."""

    INACTIVE = 0
    ACTIVE = 1
    EXPIRED = 2
