"""3-tab taskbar flyout window: Output Devices, Input Devices, and Applications."""

from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QCursor, QGuiApplication, QHideEvent, QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from soundcontroller.application.audio_service import AudioService
from soundcontroller.application.settings_store import AppSettings, SettingsStore
from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceKind
from soundcontroller.domain.exceptions import SoundControllerError
from soundcontroller.domain.models import AudioDevice, AudioSession, AudioSnapshot
from soundcontroller.ui.icon_cache import AppIconCache
from soundcontroller.ui.widgets.device_row import DeviceRow
from soundcontroller.ui.widgets.session_row import SessionRow

logger = logging.getLogger("soundcontroller.ui.flyout")


def _make_scroll_tab() -> tuple[QScrollArea, QVBoxLayout]:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    content = QWidget()
    layout = QVBoxLayout(content)
    layout.setContentsMargins(0, 6, 4, 0)
    layout.setSpacing(6)
    layout.addStretch(1)
    scroll.setWidget(content)
    return scroll, layout


def _clear_layout(layout: QVBoxLayout) -> None:
    while layout.count() > 0:
        item = layout.takeAt(0)
        if item is not None:
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()


class FlyoutWindow(QWidget):
    """Frameless 3-tab popup window anchored near the Windows system tray."""

    def __init__(
        self,
        service: AudioService,
        settings_store: SettingsStore,
        settings: AppSettings,
        *,
        on_quit: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = service
        self._settings_store = settings_store
        self._settings = settings
        self._on_quit = on_quit
        self._icon_cache = AppIconCache()
        self._kind_filter: DeviceKind | None = None

        self._device_rows: dict[str, DeviceRow] = {}
        self._session_rows: dict[str, SessionRow] = {}

        self._peak_timer = QTimer(self)
        self._peak_timer.setTimerType(Qt.TimerType.CoarseTimer)
        self._peak_timer.setInterval(settings.peak_meter_interval_ms)
        self._peak_timer.timeout.connect(self._poll_peaks)

        self.setObjectName("FlyoutRoot")
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedSize(460, 560)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Header
        header = QHBoxLayout()
        title = QLabel("SoundController")
        title.setObjectName("HeaderTitle")
        header.addWidget(title, 1)

        self._filter_all_btn = QPushButton("Tümü")
        self._filter_all_btn.setCheckable(True)
        self._filter_all_btn.setChecked(True)
        self._filter_all_btn.clicked.connect(lambda: self._set_kind_filter(None))
        header.addWidget(self._filter_all_btn)

        self._filter_phys_btn = QPushButton("Donanım")
        self._filter_phys_btn.setCheckable(True)
        self._filter_phys_btn.clicked.connect(lambda: self._set_kind_filter(DeviceKind.PHYSICAL))
        header.addWidget(self._filter_phys_btn)

        self._filter_virt_btn = QPushButton("Sanal")
        self._filter_virt_btn.setCheckable(True)
        self._filter_virt_btn.clicked.connect(lambda: self._set_kind_filter(DeviceKind.VIRTUAL))
        header.addWidget(self._filter_virt_btn)

        refresh_btn = QPushButton("Yenile")
        refresh_btn.setObjectName("IconBtn")
        refresh_btn.clicked.connect(self._handle_refresh)
        header.addWidget(refresh_btn)

        quit_btn = QPushButton("Çıkış")
        quit_btn.setObjectName("IconBtn")
        quit_btn.clicked.connect(self._on_quit)
        header.addWidget(quit_btn)

        root.addLayout(header)

        # 3-tab container
        self._tabs = QTabWidget()
        self._output_scroll, self._output_layout = _make_scroll_tab()
        self._input_scroll, self._input_layout = _make_scroll_tab()
        self._apps_scroll, self._apps_layout = _make_scroll_tab()

        self._tabs.addTab(self._output_scroll, "Ana Ses Çıkışı")
        self._tabs.addTab(self._input_scroll, "Ana Ses Girişi")
        self._tabs.addTab(self._apps_scroll, "Uygulamalar")
        root.addWidget(self._tabs, 1)

    def _set_kind_filter(self, kind: DeviceKind | None) -> None:
        self._kind_filter = kind
        self._filter_all_btn.setChecked(kind is None)
        self._filter_phys_btn.setChecked(kind == DeviceKind.PHYSICAL)
        self._filter_virt_btn.setChecked(kind == DeviceKind.VIRTUAL)
        self.apply_snapshot(self._service.snapshot())

    def _handle_refresh(self) -> None:
        try:
            snap = self._service.refresh()
        except SoundControllerError as exc:
            self._handle_error(exc, dialog=True)
            return
        self.apply_snapshot(snap)

    def _handle_error(self, exc: Exception, *, dialog: bool) -> None:
        logger.warning("Audio action failed: %s", exc)
        if dialog and self.isVisible():
            QMessageBox.warning(self, "Ses işlemi başarısız", str(exc))

    def show_near_tray(self, tray_geometry: QRect | None = None) -> None:
        """Position the flyout above the taskbar and show it."""
        self.apply_snapshot(self._service.snapshot())

        cursor_pos = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor_pos) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()

        if tray_geometry and tray_geometry.isValid():
            x = min(
                max(avail.left() + 8, tray_geometry.center().x() - self.width() // 2),
                avail.right() - self.width() - 8,
            )
            y = avail.bottom() - self.height() - 10
        else:
            x = avail.right() - self.width() - 12
            y = avail.bottom() - self.height() - 12

        self.move(QPoint(x, y))
        self.show()
        self.raise_()
        self.activateWindow()

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.WindowDeactivate:
            active_popup = QApplication.activePopupWidget()
            if active_popup is None:
                self.hide()
        return super().event(event)

    def refresh_settings(self) -> None:
        """Apply changed presentation settings (peak meter interval/enabled)."""
        self._peak_timer.setInterval(self._settings.peak_meter_interval_ms)
        if self.isVisible():
            if self._settings.peak_meter_enabled:
                self._peak_timer.start()
            else:
                self._peak_timer.stop()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._settings.peak_meter_enabled:
            self._peak_timer.setInterval(self._settings.peak_meter_interval_ms)
            self._peak_timer.start()

    def hideEvent(self, event: QHideEvent) -> None:
        self._peak_timer.stop()
        super().hideEvent(event)

    def _poll_peaks(self) -> None:
        if not self._settings.peak_meter_enabled or not self.isVisible():
            self._peak_timer.stop()
            return
        try:
            levels = self._service.get_peaks()
        except Exception as exc:
            logger.debug("Peak polling failed: %s", exc)
            return
        for device_id, level in levels.devices.items():
            row = self._device_rows.get(device_id)
            if row is not None:
                row.update_peak(level)
        for instance_id, level in levels.sessions.items():
            srow = self._session_rows.get(instance_id)
            if srow is not None:
                srow.update_peak(level)

    def _filter_devices(self, devices: list[AudioDevice]) -> list[AudioDevice]:
        result: list[AudioDevice] = []
        for dev in devices:
            if dev.id in self._settings.hidden_device_ids:
                continue
            if not self._settings.show_virtual_devices and dev.kind == DeviceKind.VIRTUAL:
                continue
            if self._kind_filter is not None and dev.kind != self._kind_filter:
                continue
            result.append(dev)
        return result

    def apply_snapshot(self, snapshot: AudioSnapshot) -> None:
        """Rebuild all 3 tabs from an AudioSnapshot while keeping the active tab."""
        self._device_rows.clear()
        self._session_rows.clear()
        _clear_layout(self._output_layout)
        _clear_layout(self._input_layout)
        _clear_layout(self._apps_layout)

        all_render = [d for d in snapshot.devices if d.flow == AudioFlow.RENDER]
        visible_render = self._filter_devices(all_render)
        visible_capture = self._filter_devices(
            [d for d in snapshot.devices if d.flow == AudioFlow.CAPTURE]
        )

        # Tab 1: Ana Ses Çıkışı
        for dev in visible_render:
            row = self._make_device_row(dev)
            self._device_rows[dev.id] = row
            self._output_layout.addWidget(row)
        if not visible_render:
            self._add_empty_label(self._output_layout, "Gösterilecek ses çıkış aygıtı yok.")
        self._output_layout.addStretch(1)

        # Tab 2: Ana Ses Girişi
        for dev in visible_capture:
            row = self._make_device_row(dev)
            self._device_rows[dev.id] = row
            self._input_layout.addWidget(row)
        if not visible_capture:
            self._add_empty_label(self._input_layout, "Gösterilecek ses giriş aygıtı yok.")
        self._input_layout.addStretch(1)

        # Tab 3: Uygulamalar
        sessions = [
            s
            for s in snapshot.sessions
            if self._settings.show_system_sounds or not s.is_system_sounds
        ]
        for sess in sessions:
            srow = self._make_session_row(sess, all_render)
            self._session_rows[sess.instance_id] = srow
            self._apps_layout.addWidget(srow)
        if not sessions:
            self._add_empty_label(self._apps_layout, "Aktif ses oturumu yok.")
        self._apps_layout.addStretch(1)

    @staticmethod
    def _add_empty_label(layout: QVBoxLayout, text: str) -> None:
        lbl = QLabel(text)
        lbl.setStyleSheet("color: #9ca3af; padding: 12px 6px;")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(lbl)

    def _make_device_row(self, dev: AudioDevice) -> DeviceRow:
        alias = self._settings.device_aliases.get(dev.id, dev.name)
        return DeviceRow(
            device=dev,
            display_name=alias,
            on_select_main=self._on_select_main_device,
            on_volume_change=self._on_device_volume,
            on_mute_toggle=self._on_device_mute,
        )

    def _make_session_row(self, sess: AudioSession, all_render: list[AudioDevice]) -> SessionRow:
        icon = self._icon_cache.get_icon(sess.executable_path)
        return SessionRow(
            session=sess,
            icon=icon,
            render_devices=all_render,
            device_aliases=self._settings.device_aliases,
            on_volume_change=self._on_session_volume,
            on_mute_toggle=self._on_session_mute,
            on_route_change=self._on_route_app,
            on_reset=self._on_reset_app,
        )

    def update_device_volume(self, device_id: str, volume: float, muted: bool) -> None:
        """Update an existing DeviceRow without rebuilding the layout."""
        row = self._device_rows.get(device_id)
        if row is not None:
            row.update_volume_state(round(volume * 100), muted)

    def update_session_volume(self, instance_id: str, volume: float, muted: bool) -> None:
        """Update an existing SessionRow without rebuilding the layout."""
        row = self._session_rows.get(instance_id)
        if row is not None:
            row.update_volume_state(round(volume * 100), muted)

    def _on_select_main_device(self, device_id: str) -> None:
        roles = (
            (AudioRole.CONSOLE, AudioRole.MULTIMEDIA, AudioRole.COMMUNICATIONS)
            if self._settings.switch_all_roles
            else (AudioRole.CONSOLE, AudioRole.MULTIMEDIA)
        )
        try:
            self._service.switch_default_device(device_id, roles=roles)
        except SoundControllerError as exc:
            self._handle_error(exc, dialog=True)

    def _on_device_volume(self, device_id: str, percent: int) -> None:
        try:
            self._service.set_device_volume(device_id, float(percent))
        except SoundControllerError as exc:
            self._handle_error(exc, dialog=False)

    def _on_device_mute(self, device_id: str, muted: bool) -> None:
        try:
            self._service.set_device_mute(device_id, muted)
        except SoundControllerError as exc:
            self._handle_error(exc, dialog=False)

    def _on_session_volume(self, instance_id: str, percent: int) -> None:
        try:
            self._service.set_app_volume(instance_id, float(percent))
        except SoundControllerError as exc:
            self._handle_error(exc, dialog=False)

    def _on_session_mute(self, instance_id: str, muted: bool) -> None:
        try:
            self._service.set_app_mute(instance_id, muted)
        except SoundControllerError as exc:
            self._handle_error(exc, dialog=False)

    def _on_route_app(self, pid: int, target_device_id: str | None) -> None:
        try:
            self._service.route_app(str(pid), target_device_id or "default")
        except SoundControllerError as exc:
            self._handle_error(exc, dialog=True)

    def _on_reset_app(self, pid: int, instance_id: str) -> None:
        try:
            self._service.set_app_mute(instance_id, False)
            self._service.set_app_volume(instance_id, 100.0)
            if pid > 0:
                self._service.route_app(str(pid), "default")
        except SoundControllerError as exc:
            self._handle_error(exc, dialog=True)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._peak_timer.stop()
        event.ignore()
        self.hide()
