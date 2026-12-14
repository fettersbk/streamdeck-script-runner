"""Top application bar mimicking the Elgato Stream Deck Windows header."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from scriptdeck_gui.core.models import DEFAULT_DEVICE_PRESETS, LiveDeviceModel


class TopBarWidget(QFrame):
    """Toolbar displaying device selector, SDK link status, security shield, and dialogs."""

    device_changed = pyqtSignal(str, int, int, str)  # device_id, cols, rows, label
    security_clicked = pyqtSignal()
    plugin_setup_clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TopBar")
        self.setFixedHeight(50)
        self._devices_data: list[tuple[str, int, int, str]] = []

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 6, 14, 6)
        layout.setSpacing(12)

        logo_lbl = QLabel()
        logo_lbl.setObjectName("AppLogo")
        logo_lbl.setToolTip("Verified Stream Deck Script Runner")
        logo_path = Path(__file__).resolve().parents[1] / "assets" / "logo.png"
        if logo_path.exists():
            pix = QPixmap(str(logo_path)).scaled(
                32, 32, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            logo_lbl.setPixmap(pix)
        logo_lbl.setFixedSize(34, 34)
        logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(logo_lbl)

        sep1 = QLabel("|")
        sep1.setStyleSheet("color: #3E3E48;")
        layout.addWidget(sep1)

        dev_lbl = QLabel("Device:")
        dev_lbl.setStyleSheet("color: #9CA3AF;")
        layout.addWidget(dev_lbl)

        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(210)
        self.device_combo.currentIndexChanged.connect(self._on_device_selected)
        layout.addWidget(self.device_combo)

        layout.addStretch(1)

        self.sdk_status_pill = QLabel("○ Connecting...")
        self.sdk_status_pill.setObjectName("StatusPillStandalone")
        self.sdk_status_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.sdk_status_pill)

        self.security_pill = QPushButton("🛡 Policy Enforced")
        self.security_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.security_pill.setToolTip("Open Security Policy Center & Integrity Controls")
        self.security_pill.clicked.connect(self.security_clicked.emit)
        layout.addWidget(self.security_pill)

        self.plugin_btn = QPushButton("Stream Deck SDK")
        self.plugin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.plugin_btn.setToolTip("Manage Elgato Stream Deck plugin installation and SDK status")
        self.plugin_btn.clicked.connect(self.plugin_setup_clicked.emit)
        layout.addWidget(self.plugin_btn)

        self.set_devices([])

    def set_devices(self, live_devices: list[LiveDeviceModel]) -> None:
        prev_id = self.device_combo.currentData()
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        self._devices_data.clear()

        for dev in live_devices:
            if not dev.is_connected:
                continue
            label = f"{dev.name} ({dev.columns}x{dev.rows}) [Live SDK]"
            self.device_combo.addItem(label, dev.id)
            self._devices_data.append((dev.id, dev.columns, dev.rows, dev.name))

        for preset in DEFAULT_DEVICE_PRESETS:
            label = preset.name
            self.device_combo.addItem(label, "default")
            self._devices_data.append(("default", preset.columns, preset.rows, preset.name))

        if prev_id is not None:
            idx = self.device_combo.findData(prev_id)
            if idx >= 0:
                self.device_combo.setCurrentIndex(idx)
        self.device_combo.blockSignals(False)

    def current_device(self) -> tuple[str, int, int, str]:
        idx = self.device_combo.currentIndex()
        if 0 <= idx < len(self._devices_data):
            return self._devices_data[idx]
        return ("default", 5, 3, "Stream Deck MK.2 (5x3)")

    def _on_device_selected(self, idx: int) -> None:
        if 0 <= idx < len(self._devices_data):
            dev_id, cols, rows, name = self._devices_data[idx]
            self.device_changed.emit(dev_id, cols, rows, name)

    def set_connection_state(self, status: str, mode: str) -> None:
        if status == "connected" and mode == "streamdeck-plugin":
            self.sdk_status_pill.setText("● SDK Connected")
            self.sdk_status_pill.setObjectName("StatusPillConnected")
            self.sdk_status_pill.setToolTip("Connected to live Elgato Stream Deck SDK plugin")
        elif status == "connected" and mode == "standalone":
            self.sdk_status_pill.setText("○ Standalone Engine")
            self.sdk_status_pill.setObjectName("StatusPillStandalone")
            self.sdk_status_pill.setToolTip("Running local Security Engine directly (Stream Deck app offline)")
        else:
            self.sdk_status_pill.setText(f"○ {status.title()}")
            self.sdk_status_pill.setObjectName("StatusPillStandalone")
        self.sdk_status_pill.style().unpolish(self.sdk_status_pill)
        self.sdk_status_pill.style().polish(self.sdk_status_pill)

    def set_security_status(self, integrity_error: str | None, strict_hash: bool) -> None:
        if integrity_error:
            self.security_pill.setText("⚠ TAMPER LOCKDOWN")
            self.security_pill.setObjectName("DangerBtn")
        elif strict_hash:
            self.security_pill.setText("🛡 Strict Hash + HMAC")
            self.security_pill.setObjectName("SuccessBtn")
        else:
            self.security_pill.setText("🛡 Policy (Relaxed Hash)")
            self.security_pill.setObjectName("WarningBtn")
        self.security_pill.style().unpolish(self.security_pill)
        self.security_pill.style().polish(self.security_pill)
