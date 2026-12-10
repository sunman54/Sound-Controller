"""Widget representing an application audio session with volume, routing, and reset."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from soundcontroller.domain.models import AudioDevice, AudioSession
from soundcontroller.ui.widgets.peak_meter import PeakMeter


class SessionRow(QFrame):
    """Card widget for per-application volume, mute, output routing, and reset."""

    def __init__(
        self,
        session: AudioSession,
        icon: QIcon,
        render_devices: list[AudioDevice],
        device_aliases: dict[str, str],
        *,
        on_volume_change: Callable[[str, int], None],
        on_mute_toggle: Callable[[str, bool], None],
        on_route_change: Callable[[int, str | None], None],
        on_reset: Callable[[int, str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.instance_id = session.instance_id
        self.pid = session.pid
        self._on_volume_change = on_volume_change
        self._on_mute_toggle = on_mute_toggle
        self._on_route_change = on_route_change
        self._on_reset = on_reset
        self._dragging = False

        self.setObjectName("CardRow")

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        # Top row: App icon + App label + Target Output Device dropdown + Reset button
        top = QHBoxLayout()
        top.setSpacing(6)

        icon_lbl = QLabel()
        icon_lbl.setFixedSize(18, 18)
        if not icon.isNull():
            icon_lbl.setPixmap(icon.pixmap(18, 18))
        top.addWidget(icon_lbl)

        title = QLabel(session.label)
        title.setToolTip(f"{session.process_name} (PID {session.pid})")
        top.addWidget(title, 1)

        self._route_combo = QComboBox()
        self._route_combo.setMaximumWidth(165)
        self._route_combo.setToolTip("Bu uygulamanın ses çıkış cihazını seç")
        self._populate_routes(render_devices, device_aliases, session.routed_device_id)
        self._route_combo.currentIndexChanged.connect(self._handle_route_selected)
        if session.is_system_sounds or session.pid <= 0:
            self._route_combo.setEnabled(False)
        top.addWidget(self._route_combo)

        self._reset_btn = QPushButton("Sıfırla")
        self._reset_btn.setToolTip("Çıkışı Sistem Varsayılanına ve sesi %100'e sıfırla")
        self._reset_btn.clicked.connect(self._handle_reset_click)
        if session.is_system_sounds or session.pid <= 0:
            self._reset_btn.setEnabled(False)
        top.addWidget(self._reset_btn)

        root.addLayout(top)

        # Bottom row: Mute button + Slider + %
        bottom = QHBoxLayout()
        bottom.setSpacing(8)

        self._mute_btn = QPushButton("Sessiz" if session.muted else "Ses")
        self._mute_btn.setObjectName("MuteBtn")
        self._mute_btn.setCheckable(True)
        self._mute_btn.setChecked(session.muted)
        self._mute_btn.setFixedWidth(54)
        self._mute_btn.clicked.connect(self._handle_mute_click)
        bottom.addWidget(self._mute_btn)

        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(0, 100)
        self._slider.setValue(session.volume_percent)
        self._slider.sliderPressed.connect(self._on_slider_pressed)
        self._slider.sliderReleased.connect(self._on_slider_released)
        self._slider.valueChanged.connect(self._handle_slider_change)
        bottom.addWidget(self._slider, 1)

        self._pct_lbl = QLabel(f"{session.volume_percent}%")
        self._pct_lbl.setFixedWidth(36)
        self._pct_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        bottom.addWidget(self._pct_lbl)

        root.addLayout(bottom)

        self._peak = PeakMeter()
        self._peak.set_level(session.peak)
        root.addWidget(self._peak)

    def _populate_routes(
        self,
        render_devices: list[AudioDevice],
        device_aliases: dict[str, str],
        current_routed_id: str | None,
    ) -> None:
        self._route_combo.blockSignals(True)
        self._route_combo.clear()
        self._route_combo.addItem("Sistem Varsayılanı", None)
        selected_idx = 0
        for idx, dev in enumerate(render_devices, start=1):
            label = device_aliases.get(dev.id, dev.name)
            self._route_combo.addItem(label, dev.id)
            if current_routed_id and dev.id.lower() == current_routed_id.lower():
                selected_idx = idx
        self._route_combo.setCurrentIndex(selected_idx)
        self._route_combo.blockSignals(False)

    def _handle_route_selected(self, index: int) -> None:
        target_id = self._route_combo.itemData(index)
        self._on_route_change(self.pid, str(target_id) if target_id else None)

    def _handle_reset_click(self) -> None:
        self._route_combo.blockSignals(True)
        self._route_combo.setCurrentIndex(0)
        self._route_combo.blockSignals(False)
        self.update_volume_state(100, False)
        self._on_reset(self.pid, self.instance_id)

    def _on_slider_pressed(self) -> None:
        self._dragging = True

    def _on_slider_released(self) -> None:
        self._dragging = False
        self._on_volume_change(self.instance_id, self._slider.value())

    def _handle_slider_change(self, value: int) -> None:
        self._pct_lbl.setText(f"{value}%")
        # While dragging, only push the value on release to avoid COM echo storms.
        if not self._dragging:
            self._on_volume_change(self.instance_id, value)

    def _handle_mute_click(self, checked: bool) -> None:
        self._mute_btn.setText("Sessiz" if checked else "Ses")
        self._on_mute_toggle(self.instance_id, checked)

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
        """Update the live peak meter for this session."""
        self._peak.set_level(level)
