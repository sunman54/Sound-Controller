"""High-level user actions shared by tray, flyout, hotkeys, and settings UI."""

from __future__ import annotations

import logging
from collections.abc import Callable

from soundcontroller.application.audio_service import AudioService
from soundcontroller.application.profile_service import ProfileService
from soundcontroller.application.settings_store import AppSettings, SettingsStore
from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceKind
from soundcontroller.domain.models import AudioDevice

logger = logging.getLogger("soundcontroller.application.controller")


class AppController:
    """Coordinates user-facing actions across all presentation surfaces."""

    def __init__(
        self,
        service: AudioService,
        settings_store: SettingsStore,
        settings: AppSettings,
    ) -> None:
        self.service = service
        self.settings_store = settings_store
        self.settings = settings
        self.profiles = ProfileService(service, settings_store, settings)
        self._listeners: list[Callable[[], None]] = []

    def add_settings_listener(self, listener: Callable[[], None]) -> None:
        """Register a callback invoked after settings are saved."""
        self._listeners.append(listener)

    def save_settings(self) -> None:
        """Persist settings and notify presentation layers."""
        self.settings_store.save(self.settings)
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:
                logger.exception("Settings listener failed")

    def set_kind_overrides(self, overrides: dict[str, DeviceKind]) -> None:
        """Apply and persist device kind overrides, refreshing the engine snapshot."""
        self.settings.device_kind_overrides = dict(overrides)
        self.save_settings()
        try:
            self.service.set_kind_overrides(overrides)
        except Exception as exc:
            logger.warning("Could not apply kind overrides immediately: %s", exc)

    def cycle_output_device(self) -> AudioDevice | None:
        """Switch to the next output device in the configured/favorite cycle."""
        snapshot = self.service.snapshot()
        visible = [
            d
            for d in snapshot.devices
            if d.flow == AudioFlow.RENDER and d.id not in self.settings.hidden_device_ids
        ]
        if not visible:
            return None

        order = self.settings.output_cycle_device_ids
        if order:
            by_id = {d.id: d for d in visible}
            candidates = [by_id[dev_id] for dev_id in order if dev_id in by_id]
        else:
            candidates = sorted(
                visible,
                key=lambda d: (d.id not in self.settings.favorite_device_ids, d.name.lower()),
            )
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]

        current_id = snapshot.default_devices.get(
            (AudioFlow.RENDER, AudioRole.MULTIMEDIA)
        ) or snapshot.default_devices.get((AudioFlow.RENDER, AudioRole.CONSOLE))
        current_idx = next(
            (idx for idx, dev in enumerate(candidates) if dev.id == current_id),
            -1,
        )
        target = candidates[(current_idx + 1) % len(candidates)]

        roles = (
            (AudioRole.CONSOLE, AudioRole.MULTIMEDIA, AudioRole.COMMUNICATIONS)
            if self.settings.switch_all_roles
            else (AudioRole.CONSOLE, AudioRole.MULTIMEDIA)
        )
        self.service.switch_default_device(target.id, roles=roles)
        return target

    def _default_device(self, flow: AudioFlow) -> AudioDevice | None:
        snapshot = self.service.snapshot()
        for role in (AudioRole.MULTIMEDIA, AudioRole.CONSOLE, AudioRole.COMMUNICATIONS):
            device_id = snapshot.default_devices.get((flow, role))
            if not device_id:
                continue
            device = next((d for d in snapshot.devices if d.id == device_id), None)
            if device is not None:
                return device
        return None

    def toggle_output_mute(self) -> AudioDevice | None:
        """Toggle mute on the current default render device."""
        device = self._default_device(AudioFlow.RENDER)
        if device is None:
            return None
        self.service.set_device_mute(device.id, not device.muted)
        return device

    def toggle_mic_mute(self) -> AudioDevice | None:
        """Toggle mute on the current default capture device."""
        device = self._default_device(AudioFlow.CAPTURE)
        if device is None:
            return None
        self.service.set_device_mute(device.id, not device.muted)
        return device

    def apply_profile(self, profile_id: str) -> list[str]:
        """Apply a saved profile and return warnings."""
        return self.profiles.apply(profile_id)

    def set_start_with_windows(self, enabled: bool) -> list[str]:
        """Enable/disable launch-at-login and persist the preference."""
        self.settings.start_with_windows = enabled
        warnings: list[str] = []
        try:
            from soundcontroller.infrastructure.windows.startup import (
                set_start_with_windows,
            )

            set_start_with_windows(enabled)
        except OSError as exc:
            warnings.append(f"Başlangıç kaydı güncellenemedi: {exc}")
        self.save_settings()
        return warnings
