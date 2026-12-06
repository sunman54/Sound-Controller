"""Thread-safe bridge forwarding AudioService DomainEvents to Qt Signals."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from soundcontroller.domain.events import (
    DefaultDeviceChanged,
    DeviceVolumeChanged,
    DomainEvent,
    EngineError,
    SessionVolumeChanged,
    SnapshotUpdated,
)


class AudioUiBridge(QObject):
    """Receives DomainEvents on any thread and emits queued Qt signals on the UI thread."""

    snapshot_updated = Signal(object)
    device_volume_changed = Signal(str, float, bool)
    session_volume_changed = Signal(str, float, bool)
    default_device_changed = Signal(object, object, str)
    engine_error = Signal(str)

    def on_domain_event(self, event: DomainEvent) -> None:
        """Slot-compatible callback passed to AudioService.subscribe()."""
        if isinstance(event, SnapshotUpdated):
            self.snapshot_updated.emit(event.snapshot)
        elif isinstance(event, DeviceVolumeChanged):
            self.device_volume_changed.emit(event.device_id, event.volume, event.muted)
        elif isinstance(event, SessionVolumeChanged):
            self.session_volume_changed.emit(event.instance_id, event.volume, event.muted)
        elif isinstance(event, DefaultDeviceChanged):
            self.default_device_changed.emit(event.flow, event.role, event.device_id)
        elif isinstance(event, EngineError):
            self.engine_error.emit(event.message)
