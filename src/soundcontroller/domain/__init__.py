"""Domain package exports."""

from soundcontroller.domain.classifier import classify_device
from soundcontroller.domain.enums import (
    AudioFlow,
    AudioRole,
    DeviceKind,
    DeviceState,
    SessionState,
)
from soundcontroller.domain.exceptions import (
    ComOperationError,
    DeviceNotFoundError,
    RoutingUnsupportedError,
    SessionNotFoundError,
    SoundControllerError,
)
from soundcontroller.domain.models import AudioDevice, AudioSession, AudioSnapshot, PeakLevels

__all__ = [
    "AudioDevice",
    "AudioFlow",
    "AudioRole",
    "AudioSession",
    "AudioSnapshot",
    "PeakLevels",
    "ComOperationError",
    "DeviceKind",
    "DeviceNotFoundError",
    "DeviceState",
    "RoutingUnsupportedError",
    "SessionNotFoundError",
    "SessionState",
    "SoundControllerError",
    "classify_device",
]
