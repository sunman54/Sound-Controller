"""PySide6 GUI application entrypoint."""

from __future__ import annotations

import contextlib
import ctypes
import logging
import sys
from collections.abc import Callable

from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from soundcontroller.application.audio_service import AudioService
from soundcontroller.application.controller import AppController
from soundcontroller.application.rule_engine import RuleEngine
from soundcontroller.application.settings_store import AppSettings, SettingsStore
from soundcontroller.domain.automation import HotkeyAction
from soundcontroller.domain.exceptions import SoundControllerError
from soundcontroller.infrastructure.logging_setup import configure_logging
from soundcontroller.infrastructure.windows.com_worker import ComAudioWorker
from soundcontroller.infrastructure.windows.hotkey_adapter import GlobalHotkeyManager
from soundcontroller.infrastructure.windows.single_instance import SingleInstanceGuard
from soundcontroller.ui.bridge import AudioUiBridge
from soundcontroller.ui.flyout_window import FlyoutWindow
from soundcontroller.ui.main_window import MainWindow
from soundcontroller.ui.theme import DARK_STYLESHEET
from soundcontroller.ui.tray_manager import TrayManager

logger = logging.getLogger("soundcontroller.ui.app")


def _set_app_user_model_id() -> None:
    with contextlib.suppress(AttributeError, OSError):
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SoundController.Desktop")


def _make_hotkey_rebinder(
    manager: GlobalHotkeyManager,
    settings: AppSettings,
) -> Callable[[], list[str]]:
    def _rebind() -> list[str]:
        return manager.rebind(settings.hotkeys)

    return _rebind


def run_gui(*, verbose: bool = False) -> int:
    """Start the SoundController system tray, flyout, automation, and settings UI."""
    configure_logging(logging.DEBUG if verbose else logging.INFO, log_to_file=True)

    guard = SingleInstanceGuard()
    if not guard.acquire():
        logger.warning("Another SoundController instance is already running.")
        return 0

    _set_app_user_model_id()
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(DARK_STYLESHEET)

    if not QSystemTrayIcon.isSystemTrayAvailable():
        logger.error("System tray is not available; the GUI cannot start.")
        guard.release()
        return 1

    settings_store = SettingsStore()
    settings = settings_store.load()

    service = AudioService(
        backend_factory=lambda on_event: ComAudioWorker(
            on_event=on_event,
            kind_overrides=settings.device_kind_overrides,
        )
    )
    bridge = AudioUiBridge()
    unsub = service.subscribe(bridge.on_domain_event)

    controller = AppController(service, settings_store, settings)

    def _quit() -> None:
        app.quit()

    flyout = FlyoutWindow(
        service=service,
        settings_store=settings_store,
        settings=settings,
        on_quit=_quit,
    )
    main_window = MainWindow(controller)
    tray_holder: list[TrayManager] = []

    def _apply_profile(profile_id: str) -> None:
        try:
            warnings = controller.apply_profile(profile_id)
        except SoundControllerError as exc:
            warnings = [str(exc)]
        if warnings and tray_holder:
            tray_holder[0].show_message("Profil uygulanamadı", "\n".join(warnings))

    tray = TrayManager(
        service=service,
        flyout=flyout,
        settings_store=settings_store,
        settings=settings,
        on_quit=_quit,
        on_open_settings=main_window.show_window,
        on_apply_profile=_apply_profile,
    )
    tray_holder.append(tray)

    def _cycle_output() -> None:
        controller.cycle_output_device()

    def _toggle_output_mute() -> None:
        controller.toggle_output_mute()

    def _toggle_mic_mute() -> None:
        controller.toggle_mic_mute()

    hotkey_manager = GlobalHotkeyManager(
        {
            HotkeyAction.CYCLE_OUTPUT: _cycle_output,
            HotkeyAction.TOGGLE_OUTPUT_MUTE: _toggle_output_mute,
            HotkeyAction.TOGGLE_MIC_MUTE: _toggle_mic_mute,
            HotkeyAction.OPEN_FLYOUT: tray.toggle_flyout,
            HotkeyAction.OPEN_SETTINGS: main_window.show_window,
        }
    )
    rebind_hotkeys = _make_hotkey_rebinder(hotkey_manager, settings)
    main_window.set_hotkey_rebinder(rebind_hotkeys)

    def _on_settings_changed() -> None:
        tray.rebuild_menu()
        flyout.refresh_settings()
        if flyout.isVisible():
            flyout.apply_snapshot(service.snapshot())

    controller.add_settings_listener(_on_settings_changed)

    rule_engine = RuleEngine(
        service,
        settings,
        on_error=lambda message: tray.show_message("SoundController kuralı", message),
    )

    def _show_engine_error(message: str) -> None:
        tray.show_message("SoundController", message)
        main_window.show_engine_error(message)

    bridge.snapshot_updated.connect(lambda snap: _on_snapshot(flyout, tray, snap))
    bridge.device_volume_changed.connect(flyout.update_device_volume)
    bridge.session_volume_changed.connect(flyout.update_session_volume)
    bridge.engine_error.connect(_show_engine_error)

    try:
        service.start()
        rule_engine.start()
        for error in rebind_hotkeys():
            logger.warning("Hotkey registration: %s", error)
        tray.show()
        return int(app.exec())
    finally:
        rule_engine.stop()
        hotkey_manager.unregister_all()
        unsub()
        tray.hide()
        main_window.hide()
        service.stop()
        guard.release()


def _on_snapshot(flyout: FlyoutWindow, tray: TrayManager, snapshot: object) -> None:
    from soundcontroller.domain.models import AudioSnapshot

    if isinstance(snapshot, AudioSnapshot):
        tray.rebuild_menu()
        if flyout.isVisible():
            flyout.apply_snapshot(snapshot)
