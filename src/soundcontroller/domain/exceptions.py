"""Domain-level exceptions for SoundController."""

from __future__ import annotations


class SoundControllerError(Exception):
    """Base exception for all SoundController errors."""


class DeviceNotFoundError(SoundControllerError):
    """Raised when a target audio device cannot be resolved."""


class SessionNotFoundError(SoundControllerError):
    """Raised when a target application audio session cannot be resolved."""


class RoutingUnsupportedError(SoundControllerError):
    """Raised when per-app audio routing is unsupported on the current OS build."""


class ComOperationError(SoundControllerError):
    """Raised when an underlying Windows COM/WinRT operation fails."""
