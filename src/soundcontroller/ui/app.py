"""PySide6 GUI application entrypoint."""

from __future__ import annotations

import logging
import sys

from PySide6.QtWidgets import QApplication

from soundcontroller.application.audio_service import AudioService
from soundcontroller.application.settings_store import SettingsStore
from soundcontroller.infrastructure.logging_setup import configure_logging
from soundcontroller.infrastructure.windows.com_worker import ComAudioWorker
from soundcontroller.infrastructure.windows.single_instance import SingleInstanceGuard
from soundcontroller.ui.bridge import AudioUiBridge
from soundcontroller.ui.flyout_window import FlyoutWindow
from soundcontroller.ui.theme import DARK_STYLESHEET
from soundcontroller.ui.tray_manager import TrayManager

logger = logging.getLogger("soundcontroller.ui.app")


def run_gui(*, verbose: bool = False) -> int:
    """Start the SoundController system tray & flyout GUI."""
    configure_logging(logging.DEBUG if verbose else logging.INFO, log_to_file=True)

    guard = SingleInstanceGuard()
    if not guard.acquire():
        logger.warning("Another SoundController instance is already running.")
        return 0

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(DARK_STYLESHEET)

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

    def _quit() -> None:
        app.quit()

    flyout = FlyoutWindow(
        service=service,
        settings_store=settings_store,
        settings=settings,
        on_quit=_quit,
    )
    tray = TrayManager(
        service=service,
        flyout=flyout,
        settings_store=settings_store,
        settings=settings,
        on_quit=_quit,
    )

    bridge.snapshot_updated.connect(lambda snap: _on_snapshot(flyout, tray, snap))
    bridge.device_volume_changed.connect(flyout.update_device_volume)
    bridge.session_volume_changed.connect(flyout.update_session_volume)

    try:
        service.start()
        tray.show()
        return int(app.exec())
    finally:
        unsub()
        tray.hide()
        service.stop()
        guard.release()


def _on_snapshot(flyout: FlyoutWindow, tray: TrayManager, snapshot: object) -> None:
    from soundcontroller.domain.models import AudioSnapshot

    if isinstance(snapshot, AudioSnapshot):
        tray.rebuild_menu()
        if flyout.isVisible():
            flyout.apply_snapshot(snapshot)
