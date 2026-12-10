"""System tray icon and context menu controller."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from soundcontroller.application.audio_service import AudioService
from soundcontroller.application.settings_store import AppSettings, SettingsStore
from soundcontroller.domain.enums import AudioFlow, AudioRole
from soundcontroller.ui.flyout_window import FlyoutWindow
from soundcontroller.ui.theme import create_tray_icon


class TrayManager:
    """Manages QSystemTrayIcon, quick-switch context menu, and Flyout toggling."""

    def __init__(
        self,
        service: AudioService,
        flyout: FlyoutWindow,
        settings_store: SettingsStore,
        settings: AppSettings,
        *,
        on_quit: Callable[[], None],
        on_open_settings: Callable[[], None] | None = None,
        on_apply_profile: Callable[[str], None] | None = None,
    ) -> None:
        self._service = service
        self._flyout = flyout
        self._settings_store = settings_store
        self._settings = settings
        self._on_quit = on_quit
        self._on_open_settings = on_open_settings
        self._on_apply_profile = on_apply_profile

        self._tray = QSystemTrayIcon(create_tray_icon(muted=False))
        self._tray.setToolTip("SoundController")
        self._menu = QMenu()
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)

        self.rebuild_menu()

    def show(self) -> None:
        """Display the tray icon."""
        self._tray.show()

    def hide(self) -> None:
        """Hide the tray icon."""
        self._tray.hide()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.toggle_flyout()

    def toggle_flyout(self) -> None:
        """Show the flyout near the tray, or hide it when already visible."""
        if self._flyout.isVisible():
            self._flyout.hide()
        else:
            self._flyout.show_near_tray(self._tray.geometry())

    def rebuild_menu(self) -> None:
        """Rebuild the quick-switch context menu from the current snapshot."""
        self._menu.clear()

        open_act = QAction("Ses Kontrolünü Aç", self._menu)
        open_act.triggered.connect(lambda: self._flyout.show_near_tray(self._tray.geometry()))
        self._menu.addAction(open_act)

        if self._on_open_settings is not None:
            settings_act = QAction("Ayarlar...", self._menu)
            settings_act.triggered.connect(self._on_open_settings)
            self._menu.addAction(settings_act)

        if self._settings.profiles and self._on_apply_profile is not None:
            profile_menu = self._menu.addMenu("Profiller")
            for profile in self._settings.profiles:
                act = QAction(profile.name, profile_menu)
                act.triggered.connect(
                    lambda _checked=False, pid=profile.id: self._on_apply_profile(pid)
                )
                profile_menu.addAction(act)

        self._menu.addSeparator()

        snap = self._service.snapshot()
        render_devs = [
            d
            for d in snap.devices
            if d.flow == AudioFlow.RENDER and d.id not in self._settings.hidden_device_ids
        ]
        capture_devs = [
            d
            for d in snap.devices
            if d.flow == AudioFlow.CAPTURE and d.id not in self._settings.hidden_device_ids
        ]

        out_menu = self._menu.addMenu("Çıkış Aygıtı (Hızlı Geçiş)")
        for dev in render_devs:
            label = self._settings.device_aliases.get(dev.id, dev.name)
            act = QAction(label, out_menu)
            act.setCheckable(True)
            act.setChecked(AudioRole.MULTIMEDIA in dev.default_roles)
            act.triggered.connect(
                lambda _checked=False, did=dev.id: self._service.switch_default_device(
                    did, roles=(AudioRole.CONSOLE, AudioRole.MULTIMEDIA)
                )
            )
            out_menu.addAction(act)

        in_menu = self._menu.addMenu("Giriş Aygıtı (Mikrofon)")
        for dev in capture_devs:
            label = self._settings.device_aliases.get(dev.id, dev.name)
            act = QAction(label, in_menu)
            act.setCheckable(True)
            act.setChecked(AudioRole.MULTIMEDIA in dev.default_roles)
            act.triggered.connect(
                lambda _checked=False, did=dev.id: self._service.switch_default_device(
                    did, roles=(AudioRole.CONSOLE, AudioRole.MULTIMEDIA, AudioRole.COMMUNICATIONS)
                )
            )
            in_menu.addAction(act)

        self._menu.addSeparator()

        virt_act = QAction("Sanal Aygıtları Göster", self._menu)
        virt_act.setCheckable(True)
        virt_act.setChecked(self._settings.show_virtual_devices)
        virt_act.triggered.connect(self._toggle_virtual_devices)
        self._menu.addAction(virt_act)

        self._menu.addSeparator()

        quit_act = QAction("Çıkış", self._menu)
        quit_act.triggered.connect(self._on_quit)
        self._menu.addAction(quit_act)

    def _toggle_virtual_devices(self, checked: bool) -> None:
        self._settings.show_virtual_devices = checked
        self._settings_store.save(self._settings)
        if self._flyout.isVisible():
            self._flyout.apply_snapshot(self._service.snapshot())

    def show_message(self, title: str, message: str) -> None:
        """Show a non-blocking tray balloon for background engine errors."""
        self._tray.showMessage(
            title,
            message,
            QSystemTrayIcon.MessageIcon.Warning,
            6000,
        )
