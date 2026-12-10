"""Profile persistence and one-shot application of audio profiles."""

from __future__ import annotations

import logging

from soundcontroller.application.audio_service import AudioService
from soundcontroller.application.settings_store import AppSettings, SettingsStore
from soundcontroller.domain.automation import AudioProfile
from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceState
from soundcontroller.domain.exceptions import SoundControllerError

logger = logging.getLogger("soundcontroller.application.profiles")


class ProfileService:
    """Stores profiles in AppSettings and applies them through AudioService."""

    def __init__(
        self,
        service: AudioService,
        settings_store: SettingsStore,
        settings: AppSettings,
    ) -> None:
        self._service = service
        self._settings_store = settings_store
        self._settings = settings

    @property
    def profiles(self) -> list[AudioProfile]:
        """Return the configured profiles."""
        return list(self._settings.profiles)

    def get(self, profile_id: str) -> AudioProfile | None:
        """Find a profile by its stable ID."""
        return next((p for p in self._settings.profiles if p.id == profile_id), None)

    def save(self, profile: AudioProfile) -> None:
        """Insert or update a profile and persist settings."""
        for idx, existing in enumerate(self._settings.profiles):
            if existing.id == profile.id:
                self._settings.profiles[idx] = profile
                break
        else:
            self._settings.profiles.append(profile)
        self._settings_store.save(self._settings)

    def delete(self, profile_id: str) -> bool:
        """Delete a profile by ID and persist settings."""
        before = len(self._settings.profiles)
        self._settings.profiles = [p for p in self._settings.profiles if p.id != profile_id]
        changed = len(self._settings.profiles) != before
        if changed:
            self._settings_store.save(self._settings)
        return changed

    def capture_current(self, name: str) -> AudioProfile:
        """Build a profile from the current default endpoints and live sessions."""
        snapshot = self._service.refresh()
        render_default = snapshot.default_devices.get((AudioFlow.RENDER, AudioRole.MULTIMEDIA))
        capture_default = snapshot.default_devices.get((AudioFlow.CAPTURE, AudioRole.MULTIMEDIA))

        routes: dict[int, tuple[str, str | None]] = {}
        for session in snapshot.sessions:
            if session.is_system_sounds or session.pid <= 0:
                continue
            if session.routed_device_id is None:
                continue
            routes.setdefault(session.pid, (session.process_name, session.routed_device_id))

        from soundcontroller.domain.automation import AppRoute

        profile = AudioProfile(
            name=name,
            output_device_id=render_default,
            input_device_id=capture_default,
            device_volumes={
                device.id: device.volume_percent
                for device in snapshot.devices
                if device.state == DeviceState.ACTIVE
            },
            app_routes=[
                AppRoute(
                    app=process_name or str(pid),
                    target_device_id=target,
                )
                for pid, (process_name, target) in routes.items()
            ],
        )
        self.save(profile)
        return profile

    def apply(self, profile_id: str) -> list[str]:
        """Apply a stored profile and return human-readable warnings."""
        profile = self.get(profile_id)
        if profile is None:
            return [f"Profil bulunamadı: {profile_id}"]
        return self.apply_profile(profile)

    def apply_profile(self, profile: AudioProfile) -> list[str]:
        """Apply a profile. Non-fatal per-item failures are collected as warnings."""
        warnings: list[str] = []
        roles = tuple(profile.roles) or (AudioRole.CONSOLE, AudioRole.MULTIMEDIA)

        if profile.output_device_id:
            try:
                self._service.switch_default_device(
                    profile.output_device_id,
                    flow=AudioFlow.RENDER,
                    roles=roles,
                )
            except SoundControllerError as exc:
                warnings.append(f"Çıkış aygıtı değiştirilemedi: {exc}")

        if profile.input_device_id:
            capture_roles = tuple(dict.fromkeys((*roles, AudioRole.COMMUNICATIONS)))
            try:
                self._service.switch_default_device(
                    profile.input_device_id,
                    flow=AudioFlow.CAPTURE,
                    roles=capture_roles,
                )
            except SoundControllerError as exc:
                warnings.append(f"Giriş aygıtı değiştirilemedi: {exc}")

        for device_id, percent in profile.device_volumes.items():
            try:
                self._service.set_device_volume(device_id, float(percent))
            except SoundControllerError as exc:
                warnings.append(f"Cihaz ses seviyesi ayarlanamadı ({device_id}): {exc}")

        for route in profile.app_routes:
            try:
                self._service.route_app(route.app, route.target_device_id or "default")
            except SoundControllerError as exc:
                warnings.append(f"Uygulama yönlendirilemedi ({route.app}): {exc}")
                continue

            if route.volume_percent is not None:
                try:
                    self._service.set_app_volume(route.app, float(route.volume_percent))
                except SoundControllerError as exc:
                    warnings.append(f"Uygulama sesi ayarlanamadı ({route.app}): {exc}")
            if route.muted is not None:
                try:
                    self._service.set_app_mute(route.app, route.muted)
                except SoundControllerError as exc:
                    warnings.append(f"Uygulama sessiz durumu ayarlanamadı ({route.app}): {exc}")

        if warnings:
            logger.warning("Profile %s applied with warnings: %s", profile.name, warnings)
        return warnings
