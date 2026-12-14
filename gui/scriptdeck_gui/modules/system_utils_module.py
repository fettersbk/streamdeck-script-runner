"""Secondary plug-and-play module demonstrating GUI modularity (Safe Web Link & Label)."""

from __future__ import annotations

from urllib.parse import urlparse

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from scriptdeck_gui.core.models import BridgeSnapshot, SlotAssignmentModel
from scriptdeck_gui.core.module_api import (
    ActionDefinition,
    BaseInspectorWidget,
    FeatureModule,
    HostContext,
    KeyPreviewSpec,
)
from scriptdeck_gui.core.module_registry import ModuleRegistry


def _is_safe_http_url(raw_url: str) -> bool:
    try:
        parsed = urlparse(raw_url.strip())
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


class SystemUtilsInspectorWidget(BaseInspectorWidget):
    """Inspector for System & Utilities actions (Safe HTTPS URL / Divider Key)."""

    def __init__(self, host: HostContext, parent: QWidget | None = None) -> None:
        super().__init__(host, parent)
        self._slot_key = ""
        self._device_id = "default"
        self._page = 0
        self._col = 0
        self._row = 0
        self._action_type = "util.open_url"

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(8)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Key Title")
        form.addRow("Key Title:", self.title_edit)

        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://docs.elgato.com/streamdeck/sdk/")
        form.addRow("Safe URL (https://):", self.url_edit)

        self.info_lbl = QLabel(
            "Only http:// and https:// URLs are permitted (file://, javascript:, and custom schemes are blocked)."
        )
        self.info_lbl.setStyleSheet("color: #9CA3AF; font-size: 11px;")
        self.info_lbl.setWordWrap(True)
        form.addRow(self.info_lbl)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        save_btn = QPushButton("Save Key")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._save)
        btn_row.addWidget(save_btn)

        test_btn = QPushButton("Open URL")
        test_btn.setObjectName("SuccessBtn")
        test_btn.clicked.connect(self._test_open)
        btn_row.addWidget(test_btn)

        clear_btn = QPushButton("Clear Key")
        clear_btn.clicked.connect(lambda: self.clear_requested.emit(self._slot_key))
        btn_row.addWidget(clear_btn)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)
        layout.addStretch(1)

    def load_slot(
        self,
        slot_key: str,
        device_id: str,
        page: int,
        col: int,
        row: int,
        slot: SlotAssignmentModel | None,
        snapshot: BridgeSnapshot,
        live_context: str | None = None,
    ) -> None:
        _ = (snapshot, live_context)
        self._slot_key = slot_key
        self._device_id = device_id
        self._page = page
        self._col = col
        self._row = row
        self._action_type = slot.action_type if slot else "util.open_url"

        is_url = self._action_type == "util.open_url"
        self.url_edit.setVisible(is_url)
        self.info_lbl.setVisible(is_url)

        self.title_edit.setText(slot.title or "" if slot else "")
        cfg = slot.module_config if slot else {}
        self.url_edit.setText(str(cfg.get("url", "")))

    def _save(self) -> None:
        url = self.url_edit.text().strip()
        if self._action_type == "util.open_url" and not _is_safe_http_url(url):
            QMessageBox.warning(self, "Invalid URL", "Only valid http:// or https:// URLs are permitted.")
            return
        slot_payload = {
            "slotKey": self._slot_key,
            "deviceId": self._device_id,
            "page": self._page,
            "col": self._col,
            "row": self._row,
            "moduleId": "system_utils",
            "actionType": self._action_type,
            "title": self.title_edit.text().strip() or ("Web Link" if self._action_type == "util.open_url" else "Label"),
            "color": "#0EA5E9" if self._action_type == "util.open_url" else "#64748B",
            "moduleConfig": {"url": url} if self._action_type == "util.open_url" else {},
        }
        self.host.call_rpc(
            "set_slot",
            {"slot": slot_payload},
            lambda ok, _res, err: self.host.notify("Utility key saved." if ok else (err or "Save failed.")),
        )

    def _test_open(self) -> None:
        if self._action_type != "util.open_url":
            return
        url = self.url_edit.text().strip()
        if not _is_safe_http_url(url):
            QMessageBox.warning(self, "Blocked URL", "Only valid http:// or https:// URLs are permitted.")
            return
        QDesktopServices.openUrl(QUrl(url))


class SystemUtilsModule(FeatureModule):
    """Demonstrates extending the GUI with an independent action category & inspector."""

    module_id = "system_utils"
    category_name = "System & Utilities"
    category_icon = "URL"
    category_order = 20

    def get_actions(self) -> list[ActionDefinition]:
        return [
            ActionDefinition(
                module_id=self.module_id,
                action_type="util.open_url",
                name="Open Safe Website",
                description="Open a validated http:// or https:// URL in the default browser.",
                badge_color="#0EA5E9",
                icon_glyph="WEB",
                default_config={"url": "https://docs.elgato.com/streamdeck/sdk/"},
            ),
            ActionDefinition(
                module_id=self.module_id,
                action_type="util.label",
                name="Section Label Key",
                description="Non-executable visual divider or label tile for organizing pages.",
                badge_color="#64748B",
                icon_glyph="LBL",
                default_config={},
            ),
        ]

    def create_inspector(self, host: HostContext, parent: QWidget | None = None) -> BaseInspectorWidget:
        return SystemUtilsInspectorWidget(host, parent=parent)

    def build_key_preview(self, slot: SlotAssignmentModel, snapshot: BridgeSnapshot) -> KeyPreviewSpec:
        _ = snapshot
        if slot.action_type == "util.open_url":
            url = str(slot.module_config.get("url", ""))
            valid = _is_safe_http_url(url)
            return KeyPreviewSpec(
                title=slot.title or "Web Link",
                glyph="WEB",
                accent_color=slot.color or "#0EA5E9",
                status_badge="trusted" if valid else "warning",
                tooltip=url or "Configure https:// URL in Property Inspector",
            )
        return KeyPreviewSpec(
            title=slot.title or "Label",
            glyph="•",
            accent_color=slot.color or "#64748B",
            status_badge="",
            tooltip="Visual organizer key",
        )

    def on_key_triggered(self, slot: SlotAssignmentModel, snapshot: BridgeSnapshot, host: HostContext) -> None:
        _ = snapshot
        if slot.action_type == "util.open_url":
            url = str(slot.module_config.get("url", ""))
            if _is_safe_http_url(url):
                QDesktopServices.openUrl(QUrl(url))
                host.append_console(f"Opened safe URL: {url}")
            else:
                host.notify("Configure a valid https:// URL first.")


def register_module(registry: ModuleRegistry) -> None:
    registry.register(SystemUtilsModule())
