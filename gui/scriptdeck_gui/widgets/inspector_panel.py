"""Modular Property Inspector container mimicking Stream Deck's bottom inspector."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QLabel, QStackedWidget, QVBoxLayout, QWidget

from scriptdeck_gui.core.models import BridgeSnapshot, SlotAssignmentModel
from scriptdeck_gui.core.module_api import BaseInspectorWidget, HostContext
from scriptdeck_gui.core.module_registry import ModuleRegistry


class InspectorPanelWidget(QWidget):
    """Dynamically mounts and switches inspector UIs provided by FeatureModule plugins."""

    clear_slot_requested = pyqtSignal(str)
    status_message = pyqtSignal(str)

    def __init__(
        self,
        registry: ModuleRegistry,
        host: HostContext,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.registry = registry
        self.host = host
        self._inspectors: dict[str, BaseInspectorWidget] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(6)

        self.header_lbl = QLabel("No key selected")
        self.header_lbl.setStyleSheet("color: #9CA3AF; font-size: 11px; font-weight: 600;")
        layout.addWidget(self.header_lbl)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        self.empty_page = QWidget()
        empty_layout = QVBoxLayout(self.empty_page)
        empty_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_msg = QLabel(
            "Select an assigned key above, or drag an action from the Actions sidebar onto a key tile."
        )
        empty_msg.setStyleSheet("color: #71717A; font-size: 12px;")
        empty_layout.addWidget(empty_msg)
        self.stack.addWidget(self.empty_page)

    def load_slot(
        self,
        device_id: str,
        page: int,
        col: int,
        row: int,
        slot: SlotAssignmentModel | None,
        snapshot: BridgeSnapshot,
        live_context: str | None = None,
    ) -> None:
        slot_key = f"{device_id}:{page}:{col},{row}"
        link_tag = "  •  Live Stream Deck SDK Key Linked" if live_context else ""
        if slot is None:
            self.header_lbl.setText(f"Key ({col}, {row})  •  Page {page + 1}{link_tag}  •  Unassigned")
            self.stack.setCurrentWidget(self.empty_page)
            return

        mod = self.registry.get_module(slot.module_id)
        if mod is None:
            self.header_lbl.setText(f"Key ({col}, {row})  •  Unknown module '{slot.module_id}'")
            self.stack.setCurrentWidget(self.empty_page)
            return

        self.header_lbl.setText(
            f"Key ({col}, {row})  •  Page {page + 1}  •  {mod.category_name} ({slot.action_type}){link_tag}"
        )

        inspector = self._inspectors.get(mod.module_id)
        if inspector is None:
            inspector = mod.create_inspector(self.host, parent=self)
            inspector.clear_requested.connect(self.clear_slot_requested.emit)
            inspector.status_message.connect(self.status_message.emit)
            self._inspectors[mod.module_id] = inspector
            self.stack.addWidget(inspector)

        inspector.load_slot(slot_key, device_id, page, col, row, slot, snapshot, live_context=live_context)
        self.stack.setCurrentWidget(inspector)
