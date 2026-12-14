"""Main window and orchestration for ScriptDeck Studio GUI."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QCloseEvent, QIcon
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from scriptdeck_gui.core.ipc_client import BridgeClient
from scriptdeck_gui.core.models import BridgeSnapshot, SlotAssignmentModel
from scriptdeck_gui.core.module_api import HostContext
from scriptdeck_gui.core.module_registry import ModuleRegistry
from scriptdeck_gui.widgets.action_sidebar import ActionSidebarWidget
from scriptdeck_gui.widgets.console_drawer import BottomDrawerWidget
from scriptdeck_gui.widgets.deck_canvas import DeckCanvasWidget
from scriptdeck_gui.widgets.security_dialog import PluginSetupDialog, SecurityPolicyDialog
from scriptdeck_gui.widgets.top_bar import TopBarWidget


def load_stylesheet() -> str:
    qss_path = Path(__file__).resolve().parent / "theme" / "streamdeck_dark.qss"
    if qss_path.exists():
        return qss_path.read_text(encoding="utf-8")
    return ""


class ScriptDeckMainWindow(QMainWindow):
    """Modular Stream Deck-styled Windows GUI connected to the hardened SDK & runner bridge."""

    def __init__(self, state_dir: str | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Stream Deck Safe Script Runner")
        logo_path = Path(__file__).resolve().parent / "assets" / "logo.png"
        if logo_path.exists():
            self.setWindowIcon(QIcon(str(logo_path)))
        self.resize(1220, 820)
        self.setMinimumSize(940, 660)

        self.registry = ModuleRegistry()
        self.registry.discover_package("scriptdeck_gui.modules")

        self.snapshot = BridgeSnapshot()
        self._auto_switched_to_live = False

        self.client = BridgeClient(state_dir=state_dir, parent=self)
        self.host = HostContext(
            rpc_caller=self._call_rpc,
            log_append=self._append_console,
            status_notifier=self._notify_status,
        )

        self._build_ui()
        self._connect_signals()

        self.statusBar().showMessage("Initializing ScriptDeck Security Engine...")
        self.client.start()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.top_bar = TopBarWidget()
        root.addWidget(self.top_bar)

        main_split = QSplitter(Qt.Orientation.Horizontal)
        main_split.setHandleWidth(1)

        # Left side: vertical splitter of Deck Canvas (top) + Bottom Drawer (inspector/console/audit)
        left_split = QSplitter(Qt.Orientation.Vertical)
        left_split.setHandleWidth(2)

        self.deck_canvas = DeckCanvasWidget(self.registry)
        left_split.addWidget(self.deck_canvas)

        self.bottom_drawer = BottomDrawerWidget(self.registry, self.host)
        left_split.addWidget(self.bottom_drawer)
        left_split.setStretchFactor(0, 3)
        left_split.setStretchFactor(1, 2)

        main_split.addWidget(left_split)

        self.action_sidebar = ActionSidebarWidget(self.registry)
        main_split.addWidget(self.action_sidebar)
        main_split.setStretchFactor(0, 4)
        main_split.setStretchFactor(1, 0)

        root.addWidget(main_split, 1)

        for err in self.registry.load_errors:
            self.bottom_drawer.append_console(err, level="error")

    def _connect_signals(self) -> None:
        self.client.snapshot_received.connect(self._on_snapshot_received)
        self.client.event_received.connect(self._on_live_event)
        self.client.connection_changed.connect(self._on_connection_changed)
        self.client.rpc_completed.connect(self.client.dispatch_callback)

        self.top_bar.device_changed.connect(self._on_device_changed)
        self.top_bar.security_clicked.connect(self._open_security_dialog)
        self.top_bar.plugin_setup_clicked.connect(self._open_plugin_dialog)

        self.deck_canvas.slot_selected.connect(self._on_slot_selected)
        self.deck_canvas.slot_triggered.connect(self._on_slot_triggered)
        self.deck_canvas.action_dropped.connect(self._on_action_dropped)
        self.deck_canvas.slot_swap_dropped.connect(self._on_slot_swapped)
        self.deck_canvas.slot_clear_requested.connect(self._on_clear_coord)
        self.deck_canvas.slot_retrust_requested.connect(self._on_retrust_coord)
        self.deck_canvas.page_changed.connect(self._on_page_changed)

        self.action_sidebar.action_assign_requested.connect(self._on_sidebar_action_activated)
        self.bottom_drawer.inspector.clear_slot_requested.connect(self._on_clear_slot_key)
        self.bottom_drawer.inspector.status_message.connect(self._notify_status)
        self.bottom_drawer.refresh_audit_requested.connect(self._refresh_audit)

    def _call_rpc(self, method: str, params: dict[str, Any] | None, callback: Any) -> None:
        self.client.send_rpc(method, params, callback)

    def _append_console(self, text: str, level: str = "info") -> None:
        self.bottom_drawer.append_console(text, level=level)

    def _notify_status(self, message: str) -> None:
        self.statusBar().showMessage(message, 5000)

    def _current_device_id(self) -> str:
        dev_id, _, _, _ = self.top_bar.current_device()
        return dev_id

    def _slot_key(self, device_id: str, page: int, col: int, row: int) -> str:
        return f"{device_id}:{page}:{col},{row}"

    def _resolve_slot(self, device_id: str, page: int, col: int, row: int) -> SlotAssignmentModel | None:
        exact = self.snapshot.slots.get(self._slot_key(device_id, page, col, row))
        if exact is not None:
            return exact
        return self.snapshot.slots.get(self._slot_key("default", page, col, row))

    def _find_live_context(self, device_id: str, col: int, row: int) -> str | None:
        for lk in self.snapshot.live_keys:
            if (lk.device_id == device_id or device_id == "default") and lk.col == col and lk.row == row:
                return lk.context
        return None

    def _refresh_view(self) -> None:
        dev_id, cols, rows, dev_name = self.top_bar.current_device()
        self.deck_canvas.set_dimensions(cols, rows, dev_name)
        self.deck_canvas.refresh_tiles(dev_id, self.snapshot)

        col, row = self.deck_canvas.selected_coord
        page = self.deck_canvas.current_page
        slot = self._resolve_slot(dev_id, page, col, row)
        live_ctx = self._find_live_context(dev_id, col, row)
        self.bottom_drawer.inspector.load_slot(dev_id, page, col, row, slot, self.snapshot, live_context=live_ctx)

        strict_hash = bool(self.snapshot.policy.get("strictHashVerification", True))
        self.top_bar.set_security_status(self.snapshot.integrity_error, strict_hash)
        self.bottom_drawer.populate_audit_log(self.snapshot.audit_log)

    def _on_connection_changed(self, status: str, mode: str) -> None:
        self.top_bar.set_connection_state(status, mode)
        if status == "connected":
            self._notify_status(f"Connected to ScriptDeck Engine ({mode})")

    def _on_snapshot_received(self, snap: BridgeSnapshot) -> None:
        self.snapshot = snap
        self.top_bar.set_devices(snap.devices)
        if not self._auto_switched_to_live and snap.devices:
            self._auto_switched_to_live = True
            self.top_bar.device_combo.setCurrentIndex(0)
        self._refresh_view()

    def _on_live_event(self, event: str, payload: Any) -> None:
        if event == "auditEvent" and isinstance(payload, dict):
            self.snapshot.audit_log.insert(0, payload)
            self.bottom_drawer.prepend_audit_event(payload)
        elif event == "executionStarted" and isinstance(payload, dict):
            sid = str(payload.get("scriptId", ""))
            name = str(payload.get("scriptName", sid))
            src = str(payload.get("triggerSource", ""))
            self.snapshot.active_script_ids.add(sid)
            self.bottom_drawer.set_console_status(f"Running '{name}' ({src})...")
            self.bottom_drawer.append_console(f"=== Started '{name}' [{src}] ===")
            self.deck_canvas.refresh_tiles(self._current_device_id(), self.snapshot)
        elif event == "executionOutput" and isinstance(payload, dict):
            stream = str(payload.get("stream", "stdout"))
            chunk = str(payload.get("chunk", ""))
            self.bottom_drawer.append_console(chunk, level="error" if stream == "stderr" else "info")
        elif event == "executionFinished" and isinstance(payload, dict):
            sid = str(payload.get("scriptId", ""))
            self.snapshot.active_script_ids.discard(sid)
            code = payload.get("exitCode")
            dur = payload.get("durationMs", 0)
            status = payload.get("status", "executed")
            if payload.get("error"):
                self.bottom_drawer.append_console(str(payload["error"]), level="error")
            self.bottom_drawer.set_console_status(f"Last run: {status} (exit={code}, {dur}ms)")
            self.deck_canvas.refresh_tiles(self._current_device_id(), self.snapshot)
        elif event == "securityAlert" and isinstance(payload, dict):
            reason = str(payload.get("reason", "Security policy blocked execution."))
            self.bottom_drawer.append_console(reason, level="security")
            self.statusBar().showMessage(f"SECURITY ALERT: {reason}", 8000)
        elif event == "keyPressed" and isinstance(payload, dict):
            self.deck_canvas.set_key_pressed_visual(int(payload.get("col", -1)), int(payload.get("row", -1)), True)
        elif event == "keyReleased" and isinstance(payload, dict):
            self.deck_canvas.set_key_pressed_visual(int(payload.get("col", -1)), int(payload.get("row", -1)), False)
        elif event in ("devicesChanged", "liveKeysChanged"):
            self._call_rpc("get_state", {}, None)

    def _on_device_changed(self, _dev_id: str, _cols: int, _rows: int, _name: str) -> None:
        self._refresh_view()

    def _on_page_changed(self, _page: int) -> None:
        self._refresh_view()

    def _on_slot_selected(self, col: int, row: int) -> None:
        dev_id = self._current_device_id()
        page = self.deck_canvas.current_page
        slot = self._resolve_slot(dev_id, page, col, row)
        live_ctx = self._find_live_context(dev_id, col, row)
        self.bottom_drawer.inspector.load_slot(dev_id, page, col, row, slot, self.snapshot, live_context=live_ctx)

    def _on_slot_triggered(self, col: int, row: int) -> None:
        dev_id = self._current_device_id()
        page = self.deck_canvas.current_page
        slot = self._resolve_slot(dev_id, page, col, row)
        if slot is None:
            return
        mod = self.registry.get_module(slot.module_id)
        if mod is not None:
            mod.on_key_triggered(slot, self.snapshot, self.host)

    def _on_sidebar_action_activated(self, action_payload: dict[str, Any]) -> None:
        col, row = self.deck_canvas.selected_coord
        self._on_action_dropped(col, row, action_payload)

    def _on_action_dropped(self, col: int, row: int, action_payload: dict[str, Any]) -> None:
        dev_id = self._current_device_id()
        page = self.deck_canvas.current_page
        slot_key = self._slot_key(dev_id, page, col, row)
        slot_dict = {
            "slotKey": slot_key,
            "deviceId": dev_id,
            "page": page,
            "col": col,
            "row": row,
            "moduleId": str(action_payload.get("moduleId", "script_runner")),
            "actionType": str(action_payload.get("actionType", "script.powershell")),
            "title": str(action_payload.get("name", "Action")),
            "color": str(action_payload.get("badgeColor", "#2E8BFF")),
            "moduleConfig": copy.deepcopy(action_payload.get("defaultConfig") or {}),
        }
        self.deck_canvas.select_coord(col, row)
        self.bottom_drawer.focus_inspector()
        live_ctx = self._find_live_context(dev_id, col, row)
        self._call_rpc("set_slot", {"slot": slot_dict, "context": live_ctx or ""}, None)

    def _on_slot_swapped(self, src_col: int, src_row: int, dst_col: int, dst_row: int) -> None:
        dev_id = self._current_device_id()
        page = self.deck_canvas.current_page
        src_slot = self._resolve_slot(dev_id, page, src_col, src_row)
        dst_slot = self._resolve_slot(dev_id, page, dst_col, dst_row)
        if src_slot is None:
            return

        new_dst = src_slot.to_dict()
        new_dst["deviceId"] = dev_id
        new_dst["page"] = page
        new_dst["col"] = dst_col
        new_dst["row"] = dst_row
        new_dst["slotKey"] = self._slot_key(dev_id, page, dst_col, dst_row)
        self._call_rpc("set_slot", {"slot": new_dst, "context": self._find_live_context(dev_id, dst_col, dst_row) or ""}, None)

        if dst_slot is not None:
            new_src = dst_slot.to_dict()
            new_src["deviceId"] = dev_id
            new_src["page"] = page
            new_src["col"] = src_col
            new_src["row"] = src_row
            new_src["slotKey"] = self._slot_key(dev_id, page, src_col, src_row)
            self._call_rpc("set_slot", {"slot": new_src, "context": self._find_live_context(dev_id, src_col, src_row) or ""}, None)
        else:
            self._call_rpc("clear_slot", {"slotKey": src_slot.slot_key}, None)
        self.deck_canvas.select_coord(dst_col, dst_row)

    def _on_clear_coord(self, col: int, row: int) -> None:
        dev_id = self._current_device_id()
        page = self.deck_canvas.current_page
        slot = self._resolve_slot(dev_id, page, col, row)
        if slot is not None:
            self._on_clear_slot_key(slot.slot_key)

    def _on_clear_slot_key(self, slot_key: str) -> None:
        self._call_rpc(
            "clear_slot",
            {"slotKey": slot_key},
            lambda ok, _r, _e: self._notify_status("Cleared key." if ok else "Failed to clear key."),
        )

    def _on_retrust_coord(self, col: int, row: int) -> None:
        dev_id = self._current_device_id()
        page = self.deck_canvas.current_page
        slot = self._resolve_slot(dev_id, page, col, row)
        if not slot or not slot.script_id:
            return
        reply = QMessageBox.question(
            self,
            "Re-trust Modified File",
            "Re-pin the SHA-256 hash of this modified script?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._call_rpc("retrust_script", {"scriptId": slot.script_id}, None)

    def _refresh_audit(self) -> None:
        self._call_rpc(
            "get_audit_log",
            {"limit": 150},
            lambda ok, res, _err: self.bottom_drawer.populate_audit_log(res) if ok and isinstance(res, list) else None,
        )

    def _open_security_dialog(self) -> None:
        dlg = SecurityPolicyDialog(self.snapshot, self.host, parent=self)
        dlg.exec()

    def _open_plugin_dialog(self) -> None:
        dlg = PluginSetupDialog(self.snapshot, parent=self)
        dlg.exec()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.client.stop()
        self.client.wait(3000)
        super().closeEvent(event)
