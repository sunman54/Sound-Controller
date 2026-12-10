"""Widget representing a single clickable audio input/output device card."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from soundcontroller.domain.enums import AudioRole
from soundcontroller.domain.models import AudioDevice
from soundcontroller.ui.widgets.peak_meter import PeakMeter


class DeviceRow(QFrame):
    """Clickable card widget to set a device as main and adjust its volume/mute."""

    def __init__(
        self,
        device: AudioDevice,
        display_name: str,
        *,
        on_select_main: Callable[[str], None],
        on_volume_change: Callable[[str, int], None],
        on_mute_toggle: Callable[[str, bool], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.device_id = device.id
        self._on_select_main = on_select_main
        self._on_volume_change = on_volume_change
        self._on_mute_toggle = on_mute_toggle
        self._dragging = False

        self.setObjectName("CardRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        is_main = (
            AudioRole.MULTIMEDIA in device.default_roles
            or AudioRole.CONSOLE in device.default_roles
        )
        self.setProperty("defaultDevice", "true" if is_main else "false")
        self.setToolTip("Ana cihaz yapmak için karta tıklayın")

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        # Top row: Kind badge + Device Name + ANA badge when active
        top = QHBoxLayout()
        top.setSpacing(6)

        badge = QLabel(device.kind.value.upper())
        badge.setObjectName("KindBadge")
        badge.setProperty("kind", device.kind.value)
        top.addWidget(badge)

        name_lbl = QLabel(display_name)
        name_lbl.setToolTip(device.name)
        name_lbl.setMinimumWidth(100)
        top.addWidget(name_lbl, 1)

        if is_main:
            main_badge = QLabel("ANA")
            main_badge.setObjectName("MainBadge")
            top.addWidget(main_badge)

        root.addLayout(top)

        # Bottom row: Mute button + Slider + %
        bottom = QHBoxLayout()
        bottom.setSpacing(8)

        self._mute_btn = QPushButton("Sessiz" if device.muted else "Ses")
        self._mute_btn.setObjectName("MuteBtn")
        self._mute_btn.setCheckable(True)
        self._mute_btn.setChecked(device.muted)
        self._mute_btn.setFixedWidth(54)
        self._mute_btn.setCursor(Qt.CursorShape.ArrowCursor)
        self._mute_btn.clicked.connect(self._handle_mute_click)
        bottom.addWidget(self._mute_btn)

        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, 100)
        self._slider.setValue(device.volume_percent)
        self._slider.setCursor(Qt.CursorShape.ArrowCursor)
        self._slider.sliderPressed.connect(self._on_slider_pressed)
        self._slider.sliderReleased.connect(self._on_slider_released)
        self._slider.valueChanged.connect(self._handle_slider_change)
        bottom.addWidget(self._slider, 1)

        self._pct_lbl = QLabel(f"{device.volume_percent}%")
        self._pct_lbl.setFixedWidth(36)
        self._pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        bottom.addWidget(self._pct_lbl)

        root.addLayout(bottom)

        self._peak = PeakMeter()
        self._peak.set_level(device.peak)
        root.addWidget(self._peak)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            child = self.childAt(event.position().toPoint())
            if child not in (self._slider, self._mute_btn):
                self._on_select_main(self.device_id)
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def _on_slider_pressed(self) -> None:
        self._dragging = True

    def _on_slider_released(self) -> None:
        self._dragging = False
        self._on_volume_change(self.device_id, self._slider.value())

    def _handle_slider_change(self, value: int) -> None:
        self._pct_lbl.setText(f"{value}%")
        # While dragging, only push the value on release to avoid COM echo storms.
        if not self._dragging:
            self._on_volume_change(self.device_id, value)

    def _handle_mute_click(self, checked: bool) -> None:
        self._mute_btn.setText("Sessiz" if checked else "Ses")
        self._on_mute_toggle(self.device_id, checked)

    def update_volume_state(self, volume_percent: int, muted: bool) -> None:
        """Update slider and mute button from external Windows events."""
        if not self._dragging:
            self._slider.blockSignals(True)
            self._slider.setValue(volume_percent)
            self._slider.blockSignals(False)
            self._pct_lbl.setText(f"{volume_percent}%")
        self._mute_btn.blockSignals(True)
        self._mute_btn.setChecked(muted)
        self._mute_btn.setText("Sessiz" if muted else "Ses")
        self._mute_btn.blockSignals(False)

    def update_peak(self, level: float) -> None:
        """Update the live peak meter for this device."""
        self._peak.set_level(level)
