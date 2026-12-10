"""Full settings window: device editor, profiles, automation rules, hotkeys, diagnostics."""

from __future__ import annotations

import logging
import os
import platform
import sys
from collections.abc import Callable
from pathlib import Path

from platformdirs import user_log_dir
from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from soundcontroller import __version__
from soundcontroller.application.controller import AppController
from soundcontroller.domain.automation import (
    AudioProfile,
    AutomationRule,
    HotkeyAction,
    RuleTrigger,
)
from soundcontroller.domain.enums import AudioFlow, AudioRole, DeviceKind
from soundcontroller.domain.models import AudioSnapshot

logger = logging.getLogger("soundcontroller.ui.main_window")

_KIND_ITEMS: tuple[tuple[str, DeviceKind | None], ...] = (
    ("Otomatik", None),
    ("Fiziksel", DeviceKind.PHYSICAL),
    ("Sanal", DeviceKind.VIRTUAL),
    ("Bluetooth", DeviceKind.BLUETOOTH),
    ("Bilinmiyor", DeviceKind.UNKNOWN),
)

_HOTKEY_FIELDS: tuple[tuple[HotkeyAction, str], ...] = (
    (HotkeyAction.CYCLE_OUTPUT, "Çıkış cihazını sırayla değiştir"),
    (HotkeyAction.TOGGLE_OUTPUT_MUTE, "Çıkışı sessize al / aç"),
    (HotkeyAction.TOGGLE_MIC_MUTE, "Mikrofonu sessize al / aç"),
    (HotkeyAction.OPEN_FLYOUT, "Hızlı kontrol panelini aç"),
    (HotkeyAction.OPEN_SETTINGS, "Ayarlar penceresini aç"),
)

_DEFAULT_HOTKEYS: dict[str, str] = {
    HotkeyAction.CYCLE_OUTPUT.value: "Ctrl+Alt+F11",
    HotkeyAction.TOGGLE_OUTPUT_MUTE.value: "Ctrl+Alt+F10",
    HotkeyAction.TOGGLE_MIC_MUTE.value: "Ctrl+Alt+F9",
}


class ProfileDialog(QDialog):
    """Create or edit a profile's name and default endpoints."""

    def __init__(
        self,
        snapshot: AudioSnapshot,
        profile: AudioProfile | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._profile = profile
        self.setWindowTitle("Profil" if profile else "Yeni Profil")
        self.setMinimumWidth(420)

        form = QFormLayout(self)
        self._name = QLineEdit(profile.name if profile else "")
        self._name.setPlaceholderText("Örn: Toplantı")
        form.addRow("Profil adı", self._name)

        self._output = QComboBox()
        self._input = QComboBox()
        for combo, flow, current in (
            (self._output, AudioFlow.RENDER, profile.output_device_id if profile else None),
            (self._input, AudioFlow.CAPTURE, profile.input_device_id if profile else None),
        ):
            combo.addItem("Değiştirme", None)
            for device in sorted(snapshot.devices, key=lambda d: d.name.lower()):
                if device.flow == flow:
                    combo.addItem(device.name, device.id)
            idx = combo.findData(current)
            combo.setCurrentIndex(max(0, idx))
        form.addRow("Çıkış aygıtı", self._output)
        form.addRow("Giriş aygıtı", self._input)

        if profile:
            info = QLabel(
                f"{len(profile.app_routes)} uygulama yönlendirmesi ve "
                f"{len(profile.device_volumes)} cihaz ses seviyesi korunacak."
            )
            info.setWordWrap(True)
            form.addRow(info)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def result_profile(self) -> AudioProfile:
        base = self._profile or AudioProfile(name=self._name.text().strip() or "Profil")
        return base.model_copy(
            update={
                "name": self._name.text().strip() or base.name,
                "output_device_id": self._output.currentData(),
                "input_device_id": self._input.currentData(),
            }
        )


class RuleDialog(QDialog):
    """Create or edit an automation rule."""

    def __init__(
        self,
        snapshot: AudioSnapshot,
        rule: AutomationRule | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._rule = rule
        self.setWindowTitle("Kural" if rule else "Yeni Kural")
        self.setMinimumWidth(460)

        form = QFormLayout(self)
        self._enabled = QCheckBox("Etkin")
        self._enabled.setChecked(rule.enabled if rule else True)
        form.addRow(self._enabled)

        self._name = QLineEdit(rule.name if rule else "")
        self._name.setPlaceholderText("Örn: Discord her zaman VoiceMeeter'a")
        form.addRow("Kural adı", self._name)

        self._trigger = QComboBox()
        self._trigger.addItem("Uygulama açıldığında", RuleTrigger.APP_STARTED)
        self._trigger.addItem("Cihaz bağlandığında", RuleTrigger.DEVICE_CONNECTED)
        if rule:
            self._trigger.setCurrentIndex(self._trigger.findData(rule.trigger))
        form.addRow("Tetikleyici", self._trigger)

        self._match = QLineEdit(rule.match if rule else "")
        self._match.setPlaceholderText("Uygulama adı/penceresi veya cihaz adı")
        form.addRow("Eşleşme", self._match)

        self._target = QComboBox()
        self._target.addItem("Sistem Varsayılanı", None)
        for device in sorted(snapshot.devices, key=lambda d: d.name.lower()):
            if device.flow == AudioFlow.RENDER:
                self._target.addItem(device.name, device.id)
        if rule and rule.target_device_id:
            idx = self._target.findData(rule.target_device_id)
            self._target.setCurrentIndex(max(0, idx))
        form.addRow("Hedef çıkış", self._target)

        self._flow = QComboBox()
        self._flow.addItem("Çalma (Render)", AudioFlow.RENDER)
        self._flow.addItem("Kayıt (Capture)", AudioFlow.CAPTURE)
        if rule:
            self._flow.setCurrentIndex(self._flow.findData(rule.flow))
        form.addRow("Akış", self._flow)

        hint = QLabel(
            "Uygulama kuralı: eşleşen uygulama açıldığında hedef çıkışa yönlendirilir.\n"
            "Cihaz kuralı: eşleşen cihaz bağlandığında varsayılan yapılır."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #9ca3af;")
        form.addRow(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._validate)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

        self._trigger.currentIndexChanged.connect(self._sync_target_state)
        self._sync_target_state()

    def _sync_target_state(self) -> None:
        is_app = self._trigger.currentData() == RuleTrigger.APP_STARTED
        self._target.setEnabled(is_app)

    def _validate(self) -> None:
        if not self._name.text().strip() or not self._match.text().strip():
            QMessageBox.warning(self, "Eksik bilgi", "Kural adı ve eşleşme alanı zorunludur.")
            return
        self.accept()

    def result_rule(self) -> AutomationRule:
        trigger = self._trigger.currentData()
        base = self._rule or AutomationRule(
            name=self._name.text().strip() or "Kural",
            match=self._match.text().strip() or "x",
        )
        target = self._target.currentData() if trigger == RuleTrigger.APP_STARTED else None
        return base.model_copy(
            update={
                "name": self._name.text().strip() or base.name,
                "enabled": self._enabled.isChecked(),
                "trigger": trigger,
                "match": self._match.text().strip() or base.match,
                "target_device_id": target,
                "flow": self._flow.currentData(),
                "roles": [AudioRole.MULTIMEDIA, AudioRole.CONSOLE],
            }
        )


class MainWindow(QWidget):
    """Tabbed settings and diagnostics window shown from the tray menu."""

    def __init__(
        self,
        controller: AppController,
        *,
        on_settings_changed: Callable[[], None] | None = None,
        rebind_hotkeys: Callable[[], list[str]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._service = controller.service
        self._settings = controller.settings
        self._on_settings_changed = on_settings_changed
        self._rebind_hotkeys = rebind_hotkeys
        self._device_rows: list[dict[str, object]] = []
        self._rule_items: dict[str, QListWidgetItem] = {}

        self.setObjectName("FlyoutRoot")
        self.setWindowTitle(f"SoundController {__version__} — Ayarlar")
        self.resize(780, 620)
        self._build_ui()

    # ------------------------------------------------------------------ build
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        header = QHBoxLayout()
        title = QLabel("SoundController Ayarları")
        title.setObjectName("HeaderTitle")
        header.addWidget(title, 1)
        self._status = QLabel("")
        self._status.setStyleSheet("color: #9ca3af;")
        header.addWidget(self._status)
        root.addLayout(header)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_devices_tab(), "Cihazlar")
        self._tabs.addTab(self._build_profiles_tab(), "Profiller")
        self._tabs.addTab(self._build_rules_tab(), "Kurallar")
        self._tabs.addTab(self._build_hotkeys_tab(), "Kısayollar")
        self._tabs.addTab(self._build_diagnostics_tab(), "Teşhis")
        root.addWidget(self._tabs, 1)

    def _build_devices_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        hint = QLabel(
            "Cihazları gizleyebilir, takma ad verebilir, favori seçebilir ve "
            "fiziksel/sanal sınıflandırmasını elle düzeltebilirsiniz."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #9ca3af;")
        layout.addWidget(hint)

        self._device_table = QTableWidget(0, 5)
        self._device_table.setHorizontalHeaderLabels(
            ["Gizle", "Cihaz", "Tür", "Takma ad", "Favori"]
        )
        self._device_table.verticalHeader().setVisible(False)
        self._device_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._device_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        layout.addWidget(self._device_table, 1)

        options = QHBoxLayout()
        self._show_virtual_check = QCheckBox("Sanal aygıtları göster")
        self._show_system_check = QCheckBox("Sistem seslerini göster")
        self._switch_all_check = QCheckBox("Tüm rolleri birlikte değiştir")
        self._peak_check = QCheckBox("Canlı peak meter")
        for checkbox in (
            self._show_virtual_check,
            self._show_system_check,
            self._switch_all_check,
            self._peak_check,
        ):
            options.addWidget(checkbox)
        options.addStretch(1)
        layout.addLayout(options)

        buttons = QHBoxLayout()
        refresh = QPushButton("Yenile")
        refresh.clicked.connect(self._refresh_devices)
        save = QPushButton("Cihaz Ayarlarını Kaydet")
        save.clicked.connect(self._save_devices)
        buttons.addWidget(refresh)
        buttons.addStretch(1)
        buttons.addWidget(save)
        layout.addLayout(buttons)
        return page

    def _build_profiles_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        hint = QLabel(
            "Profiller varsayılan giriş/çıkışı, cihaz ses seviyelerini ve uygulama "
            "yönlendirmelerini tek tıkla uygular."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #9ca3af;")
        layout.addWidget(hint)

        self._profile_list = QListWidget()
        layout.addWidget(self._profile_list, 1)

        buttons = QHBoxLayout()
        apply_btn = QPushButton("Uygula")
        new_btn = QPushButton("Yeni")
        capture_btn = QPushButton("Mevcut Durumdan Kaydet")
        edit_btn = QPushButton("Düzenle")
        delete_btn = QPushButton("Sil")
        apply_btn.clicked.connect(self._apply_selected_profile)
        new_btn.clicked.connect(self._new_profile)
        capture_btn.clicked.connect(self._capture_profile)
        edit_btn.clicked.connect(self._edit_selected_profile)
        delete_btn.clicked.connect(self._delete_selected_profile)
        for btn in (apply_btn, new_btn, capture_btn, edit_btn, delete_btn):
            buttons.addWidget(btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return page

    def _build_rules_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        hint = QLabel(
            "Kurallar uygulama açılışında otomatik yönlendirme veya cihaz "
            "bağlandığında varsayılan cihaz değiştirme yapar."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #9ca3af;")
        layout.addWidget(hint)

        self._rule_list = QListWidget()
        self._rule_list.itemChanged.connect(self._handle_rule_item_changed)
        layout.addWidget(self._rule_list, 1)

        buttons = QHBoxLayout()
        add_btn = QPushButton("Ekle")
        edit_btn = QPushButton("Düzenle")
        delete_btn = QPushButton("Sil")
        add_btn.clicked.connect(self._add_rule)
        edit_btn.clicked.connect(self._edit_selected_rule)
        delete_btn.clicked.connect(self._delete_selected_rule)
        buttons.addWidget(add_btn)
        buttons.addWidget(edit_btn)
        buttons.addWidget(delete_btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        return page

    def _build_hotkeys_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        help_lbl = QLabel(
            "Kısayol biçimi: Ctrl+Alt+F11, Ctrl+Shift+M, Win+Alt+Q. "
            "Değiştirici tuş (Ctrl/Alt/Shift/Win) zorunludur."
        )
        help_lbl.setWordWrap(True)
        help_lbl.setStyleSheet("color: #9ca3af;")
        layout.addWidget(help_lbl)

        form = QFormLayout()
        self._hotkey_edits: dict[HotkeyAction, QLineEdit] = {}
        for action, label in _HOTKEY_FIELDS:
            edit = QLineEdit(self._settings.hotkey(action))
            edit.setPlaceholderText("Boş bırakılırsa atanmaz")
            self._hotkey_edits[action] = edit
            form.addRow(label, edit)
        layout.addLayout(form)

        buttons = QHBoxLayout()
        save = QPushButton("Kısayolları Kaydet")
        defaults = QPushButton("Varsayılanlar")
        save.clicked.connect(self._save_hotkeys)
        defaults.clicked.connect(self._restore_default_hotkeys)
        buttons.addWidget(save)
        buttons.addWidget(defaults)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addStretch(1)
        return page

    def _build_diagnostics_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self._diagnostics = QLabel("Yükleniyor...")
        self._diagnostics.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._diagnostics.setWordWrap(True)
        layout.addWidget(self._diagnostics)

        self._startup_check = QCheckBox("Windows başlangıcında otomatik çalıştır")
        self._startup_check.setChecked(self._settings.start_with_windows)
        self._startup_check.toggled.connect(self._toggle_startup)
        layout.addWidget(self._startup_check)

        buttons = QHBoxLayout()
        refresh = QPushButton("Teşhisi Yenile")
        open_logs = QPushButton("Log Klasörünü Aç")
        open_windows = QPushButton("Windows Ses Ayarları")
        refresh.clicked.connect(self._refresh_diagnostics)
        open_logs.clicked.connect(self._open_log_folder)
        open_windows.clicked.connect(self._open_windows_sound_settings)
        buttons.addWidget(refresh)
        buttons.addWidget(open_logs)
        buttons.addWidget(open_windows)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addStretch(1)
        return page

    # ----------------------------------------------------------------- data
    def set_hotkey_rebinder(self, callback: Callable[[], list[str]]) -> None:
        """Install the callback used to re-register global shortcuts after saving."""
        self._rebind_hotkeys = callback

    def show_window(self) -> None:
        """Show, raise, and focus the settings window."""
        self.show()
        self.raise_()
        self.activateWindow()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.refresh_all()

    def closeEvent(self, event: QCloseEvent) -> None:
        event.ignore()
        self.hide()

    def refresh_all(self) -> None:
        """Reload devices, profiles, rules, hotkeys, and diagnostics."""
        try:
            snapshot = self._service.refresh()
        except Exception as exc:
            self._set_status(f"Yenilenemedi: {exc}")
            snapshot = self._service.snapshot()
        self._populate_devices(snapshot)
        self._show_virtual_check.setChecked(self._settings.show_virtual_devices)
        self._show_system_check.setChecked(self._settings.show_system_sounds)
        self._switch_all_check.setChecked(self._settings.switch_all_roles)
        self._peak_check.setChecked(self._settings.peak_meter_enabled)
        self._populate_profiles()
        self._populate_rules()
        for action, edit in self._hotkey_edits.items():
            edit.setText(self._settings.hotkey(action))
        self._startup_check.blockSignals(True)
        self._startup_check.setChecked(self._settings.start_with_windows)
        self._startup_check.blockSignals(False)
        self._refresh_diagnostics()

    def _refresh_devices(self) -> None:
        try:
            snapshot = self._service.refresh()
        except Exception as exc:
            self._set_status(f"Cihazlar yenilenemedi: {exc}")
            return
        self._populate_devices(snapshot)
        self._set_status("Cihaz listesi yenilendi.")

    def _populate_devices(self, snapshot: AudioSnapshot) -> None:
        devices = sorted(snapshot.devices, key=lambda d: (d.flow.value, d.name.lower()))
        self._device_table.setRowCount(0)
        self._device_rows.clear()

        for device in devices:
            row = self._device_table.rowCount()
            self._device_table.insertRow(row)

            hide_item = QTableWidgetItem()
            hide_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            hide_item.setCheckState(
                Qt.CheckState.Checked
                if device.id in self._settings.hidden_device_ids
                else Qt.CheckState.Unchecked
            )
            hide_item.setData(Qt.ItemDataRole.UserRole, device.id)
            self._device_table.setItem(row, 0, hide_item)

            name = f"[{device.flow.value}] {device.name}"
            self._device_table.setItem(row, 1, QTableWidgetItem(name))

            kind_combo = QComboBox()
            for label, kind in _KIND_ITEMS:
                kind_combo.addItem(label, kind)
            override = self._settings.device_kind_overrides.get(device.id)
            kind_combo.setCurrentIndex(kind_combo.findData(override))
            self._device_table.setCellWidget(row, 2, kind_combo)

            alias_edit = QLineEdit(self._settings.device_aliases.get(device.id, ""))
            alias_edit.setPlaceholderText(device.name)
            self._device_table.setCellWidget(row, 3, alias_edit)

            fav_item = QTableWidgetItem()
            fav_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            fav_item.setCheckState(
                Qt.CheckState.Checked
                if device.id in self._settings.favorite_device_ids
                else Qt.CheckState.Unchecked
            )
            self._device_table.setItem(row, 4, fav_item)

            self._device_rows.append(
                {
                    "id": device.id,
                    "hide": hide_item,
                    "kind": kind_combo,
                    "alias": alias_edit,
                    "favorite": fav_item,
                }
            )

        self._device_table.resizeColumnsToContents()
        self._device_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )

    def _save_devices(self) -> None:
        hidden: set[str] = set()
        favorites: set[str] = set()
        aliases: dict[str, str] = {}
        overrides: dict[str, DeviceKind] = {}

        for row in self._device_rows:
            dev_id = str(row["id"])
            hide_item = row["hide"]
            fav_item = row["favorite"]
            kind_combo = row["kind"]
            alias = row["alias"]
            assert isinstance(hide_item, QTableWidgetItem)
            assert isinstance(fav_item, QTableWidgetItem)
            assert isinstance(kind_combo, QComboBox)
            assert isinstance(alias, QLineEdit)

            if hide_item.checkState() == Qt.CheckState.Checked:
                hidden.add(dev_id)
            if fav_item.checkState() == Qt.CheckState.Checked:
                favorites.add(dev_id)
            text = alias.text().strip()
            if text:
                aliases[dev_id] = text
            kind = kind_combo.currentData()
            if isinstance(kind, DeviceKind):
                overrides[dev_id] = kind

        self._settings.hidden_device_ids = hidden
        self._settings.favorite_device_ids = favorites
        self._settings.device_aliases = aliases
        self._settings.device_kind_overrides = overrides
        self._settings.show_virtual_devices = self._show_virtual_check.isChecked()
        self._settings.show_system_sounds = self._show_system_check.isChecked()
        self._settings.switch_all_roles = self._switch_all_check.isChecked()
        self._settings.peak_meter_enabled = self._peak_check.isChecked()
        self._settings.output_cycle_device_ids = [
            dev_id for dev_id in self._settings.output_cycle_device_ids if dev_id in favorites
        ]
        self._persist(extra=lambda: self._service.set_kind_overrides(overrides))
        self._set_status("Cihaz ayarları kaydedildi.")
        self.refresh_all()

    def _populate_profiles(self) -> None:
        self._profile_list.clear()
        for profile in self._settings.profiles:
            item = QListWidgetItem(profile.name)
            item.setData(Qt.ItemDataRole.UserRole, profile.id)
            item.setToolTip(
                f"Çıkış: {profile.output_device_id or 'değişmez'} | "
                f"Giriş: {profile.input_device_id or 'değişmez'} | "
                f"{len(profile.app_routes)} uygulama yönlendirmesi"
            )
            self._profile_list.addItem(item)

    def _selected_profile_id(self) -> str | None:
        item = self._profile_list.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _apply_selected_profile(self) -> None:
        profile_id = self._selected_profile_id()
        if profile_id is None:
            self._set_status("Önce bir profil seçin.")
            return
        try:
            warnings = self._controller.apply_profile(profile_id)
        except Exception as exc:
            QMessageBox.warning(self, "Profil hatası", str(exc))
            return
        if warnings:
            QMessageBox.warning(self, "Profil uyarıları", "\n".join(warnings))
        self._set_status("Profil uygulandı.")
        self.refresh_all()

    def _new_profile(self) -> None:
        dialog = ProfileDialog(self._service.snapshot(), parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._controller.profiles.save(dialog.result_profile())
            self._persist()
            self._populate_profiles()
            self._set_status("Yeni profil oluşturuldu.")

    def _capture_profile(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        name, ok = QInputDialog.getText(self, "Mevcut Durumdan Kaydet", "Profil adı:")
        if not ok or not name.strip():
            return
        try:
            self._controller.profiles.capture_current(name.strip())
        except Exception as exc:
            QMessageBox.warning(self, "Profil kaydedilemedi", str(exc))
            return
        self._persist()
        self._populate_profiles()
        self._set_status("Mevcut durum profil olarak kaydedildi.")

    def _edit_selected_profile(self) -> None:
        profile_id = self._selected_profile_id()
        profile = self._controller.profiles.get(profile_id) if profile_id else None
        if profile is None:
            self._set_status("Önce bir profil seçin.")
            return
        dialog = ProfileDialog(self._service.snapshot(), profile, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._controller.profiles.save(dialog.result_profile())
            self._persist()
            self._populate_profiles()
            self._set_status("Profil güncellendi.")

    def _delete_selected_profile(self) -> None:
        profile_id = self._selected_profile_id()
        if profile_id is None:
            return
        if (
            QMessageBox.question(self, "Profili sil", "Seçili profil silinsin mi?")
            != QMessageBox.StandardButton.Yes
        ):
            return
        if self._controller.profiles.delete(profile_id):
            self._persist()
            self._populate_profiles()
            self._set_status("Profil silindi.")

    def _populate_rules(self) -> None:
        self._rule_list.blockSignals(True)
        self._rule_list.clear()
        self._rule_items.clear()
        devices = {d.id: d.name for d in self._service.snapshot().devices}
        for rule in self._settings.rules:
            target = devices.get(rule.target_device_id or "", "Sistem Varsayılanı")
            if rule.trigger == RuleTrigger.APP_STARTED:
                text = f"{rule.name} — Uygulama: {rule.match} → {target}"
            else:
                text = f"{rule.name} — Cihaz bağlanınca: {rule.match}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, rule.id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if rule.enabled else Qt.CheckState.Unchecked)
            self._rule_list.addItem(item)
            self._rule_items[rule.id] = item
        self._rule_list.blockSignals(False)

    def _handle_rule_item_changed(self, item: QListWidgetItem) -> None:
        rule_id = str(item.data(Qt.ItemDataRole.UserRole))
        enabled = item.checkState() == Qt.CheckState.Checked
        for rule in self._settings.rules:
            if rule.id == rule_id:
                rule.enabled = enabled
                break
        self._controller.save_settings()
        self._set_status("Kural durumu güncellendi.")

    def _add_rule(self) -> None:
        dialog = RuleDialog(self._service.snapshot(), parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._settings.rules.append(dialog.result_rule())
            self._persist()
            self._populate_rules()
            self._set_status("Kural eklendi.")

    def _selected_rule_id(self) -> str | None:
        item = self._rule_list.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _edit_selected_rule(self) -> None:
        rule_id = self._selected_rule_id()
        rule = next((r for r in self._settings.rules if r.id == rule_id), None)
        if rule is None:
            self._set_status("Önce bir kural seçin.")
            return
        dialog = RuleDialog(self._service.snapshot(), rule, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            updated = dialog.result_rule()
            for idx, existing in enumerate(self._settings.rules):
                if existing.id == rule_id:
                    self._settings.rules[idx] = updated
                    break
            self._persist()
            self._populate_rules()
            self._set_status("Kural güncellendi.")

    def _delete_selected_rule(self) -> None:
        rule_id = self._selected_rule_id()
        if rule_id is None:
            return
        self._settings.rules = [r for r in self._settings.rules if r.id != rule_id]
        self._persist()
        self._populate_rules()
        self._set_status("Kural silindi.")

    def _save_hotkeys(self) -> None:
        hotkeys: dict[str, str] = {}
        for action, edit in self._hotkey_edits.items():
            text = edit.text().strip()
            if text:
                hotkeys[action.value] = text
        self._settings.hotkeys = hotkeys
        self._persist()
        if self._rebind_hotkeys is not None:
            errors = self._rebind_hotkeys()
            if errors:
                QMessageBox.warning(
                    self,
                    "Kısayol kayıt sorunları",
                    "\n".join(errors),
                )
                self._set_status("Kısayollar kısmen kaydedildi.")
                return
        self._set_status("Kısayollar kaydedildi.")

    def _restore_default_hotkeys(self) -> None:
        for action, edit in self._hotkey_edits.items():
            edit.setText(_DEFAULT_HOTKEYS.get(action.value, ""))
        self._save_hotkeys()

    def _refresh_diagnostics(self) -> None:
        try:
            snapshot = self._service.snapshot()
            info = self._service.engine_info()
        except Exception as exc:
            self._diagnostics.setText(f"Motor bilgisi alınamadı: {exc}")
            return
        log_dir = Path(user_log_dir("SoundController", appauthor=False))
        lines = [
            f"SoundController: {__version__}",
            f"Python: {sys.version.split()[0]} ({platform.architecture()[0]})",
            f"Platform: {platform.platform()}",
            f"Cihaz: {len([d for d in snapshot.devices if d.flow == AudioFlow.RENDER])} çıkış, "
            f"{len([d for d in snapshot.devices if d.flow == AudioFlow.CAPTURE])} giriş",
            f"Oturum: {len(snapshot.sessions)}",
            f"Uygulama bazlı yönlendirme: "
            f"{'destekleniyor' if info.get('router_supported') else 'desteklenmiyor'}",
            f"COM worker: {info.get('worker_thread', '-')}",
            f"Ayarlar: {self._controller.settings_store.path}",
            f"Loglar: {log_dir}",
        ]
        self._diagnostics.setText("\n".join(lines))

    def _open_log_folder(self) -> None:
        log_dir = Path(user_log_dir("SoundController", appauthor=False))
        log_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(log_dir)
        except OSError as exc:
            self._set_status(f"Klasör açılamadı: {exc}")

    def _open_windows_sound_settings(self) -> None:
        try:
            os.startfile("ms-settings:apps-volume")
        except OSError as exc:
            self._set_status(f"Ayarlar açılamadı: {exc}")

    def _toggle_startup(self, checked: bool) -> None:
        warnings = self._controller.set_start_with_windows(checked)
        if warnings:
            QMessageBox.warning(self, "Başlangıç ayarı", "\n".join(warnings))
            self._startup_check.blockSignals(True)
            self._startup_check.setChecked(self._settings.start_with_windows)
            self._startup_check.blockSignals(False)
        else:
            self._set_status("Başlangıç ayarı güncellendi.")

    def _persist(self, *, extra: Callable[[], None] | None = None) -> None:
        self._controller.save_settings()
        if extra is not None:
            try:
                extra()
            except Exception as exc:
                logger.warning("Post-save action failed: %s", exc)
        if self._on_settings_changed is not None:
            try:
                self._on_settings_changed()
            except Exception:
                logger.exception("Settings-changed callback failed")

    def _set_status(self, text: str) -> None:
        self._status.setText(text)

    def show_engine_error(self, message: str) -> None:
        """Display a non-modal engine error in the header status area."""
        self._set_status(f"Motor hatası: {message}")


__all__ = ["MainWindow", "ProfileDialog", "RuleDialog"]
