"""Core Script & Executable Runner feature module for ScriptDeck Studio."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from scriptdeck_gui.core.models import BridgeSnapshot, ScriptBindingModel, SlotAssignmentModel
from scriptdeck_gui.core.module_api import (
    ActionDefinition,
    BaseInspectorWidget,
    FeatureModule,
    HostContext,
    KeyPreviewSpec,
)
from scriptdeck_gui.core.module_registry import ModuleRegistry

RUNNER_COLOR_PRESETS = [
    ("Elgato Blue", "#2E8BFF"),
    ("PowerShell Azure", "#2563EB"),
    ("Python Emerald", "#10B981"),
    ("Node Lime", "#22C55E"),
    ("Warning Amber", "#F59E0B"),
    ("Alert Crimson", "#EF4444"),
    ("Studio Slate", "#64748B"),
]

RUNNER_GLYPHS = {
    "powershell": "PS>",
    "python": "PY",
    "node": "JS",
    "executable": "EXE",
    "batch": "BAT",
}

RUNNER_FILE_FILTERS = {
    "powershell": "PowerShell Scripts (*.ps1);;All Files (*.*)",
    "python": "Python Scripts (*.py);;All Files (*.*)",
    "node": "Node.js Scripts (*.js *.mjs *.cjs);;All Files (*.*)",
    "executable": "Executables (*.exe *.com);;All Files (*.*)",
    "batch": "Batch Scripts (*.bat *.cmd);;All Files (*.*)",
}


def _compute_local_sha256(path_str: str) -> str | None:
    try:
        p = Path(path_str)
        if not p.is_file():
            return None
        h = hashlib.sha256()
        with p.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _runner_from_action_type(action_type: str) -> str:
    if action_type.startswith("script."):
        return action_type.split(".", 1)[1]
    return "powershell"


class ScriptRunnerInspectorWidget(BaseInspectorWidget):
    """Stream Deck-style Property Inspector for configuring and verifying scripts."""

    def __init__(self, host: HostContext, parent: QWidget | None = None) -> None:
        super().__init__(host, parent)
        self._slot_key = ""
        self._device_id = "default"
        self._page = 0
        self._col = 0
        self._row = 0
        self._action_type = "script.powershell"
        self._live_context: str | None = None
        self._current_script: ScriptBindingModel | None = None
        self._snapshot = BridgeSnapshot()

        root = QHBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(16)

        # Left Column: Identity, Path, Arguments
        left_form = QFormLayout()
        left_form.setSpacing(7)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Button Title (e.g. Deploy, Diagnostics)")
        left_form.addRow("Key Title:", self.title_edit)

        runner_row = QHBoxLayout()
        self.runner_combo = QComboBox()
        for r_key, r_label in [
            ("powershell", "PowerShell (.ps1)"),
            ("python", "Python (.py)"),
            ("node", "Node.js (.js/.mjs)"),
            ("executable", "Executable (.exe)"),
            ("batch", "Batch (.bat/.cmd - Policy Guarded)"),
        ]:
            self.runner_combo.addItem(r_label, r_key)
        runner_row.addWidget(self.runner_combo, 1)

        self.color_combo = QComboBox()
        for cname, chex in RUNNER_COLOR_PRESETS:
            self.color_combo.addItem(cname, chex)
        runner_row.addWidget(self.color_combo)
        left_form.addRow("Runner & Color:", runner_row)

        path_row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText(r"C:\Path\To\YourScript.ps1")
        path_row.addWidget(self.path_edit, 1)
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_script)
        path_row.addWidget(browse_btn)
        left_form.addRow("Target File:", path_row)

        cwd_row = QHBoxLayout()
        self.cwd_edit = QLineEdit()
        self.cwd_edit.setPlaceholderText("Optional (defaults to script folder)")
        cwd_row.addWidget(self.cwd_edit, 1)
        cwd_btn = QPushButton("Folder...")
        cwd_btn.clicked.connect(self._browse_cwd)
        cwd_row.addWidget(cwd_btn)
        left_form.addRow("Working Dir:", cwd_row)

        self.args_edit = QPlainTextEdit()
        self.args_edit.setPlaceholderText("One argument per line (passed safely with shell=false, no shell injection)")
        self.args_edit.setMaximumHeight(64)
        left_form.addRow("Arguments:", self.args_edit)

        root.addLayout(left_form, 3)

        # Right Column: Safety Options, SHA-256 Status, Action Buttons
        right_col = QVBoxLayout()
        right_col.setSpacing(8)

        opts_form = QFormLayout()
        opts_form.setSpacing(6)
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(500, 3600000)
        self.timeout_spin.setSingleStep(1000)
        self.timeout_spin.setSuffix(" ms")
        self.timeout_spin.setValue(30000)
        opts_form.addRow("Timeout:", self.timeout_spin)

        self.confirm_cb = QCheckBox("Require confirmation (double-press on Deck / prompt in GUI)")
        opts_form.addRow(self.confirm_cb)

        self.concurrent_cb = QCheckBox("Allow overlapping runs")
        opts_form.addRow(self.concurrent_cb)

        self.enabled_cb = QCheckBox("Enabled")
        self.enabled_cb.setChecked(True)
        opts_form.addRow(self.enabled_cb)
        right_col.addLayout(opts_form)

        self.security_banner = QLabel("Unapproved draft - click Save & Approve to pin SHA-256")
        self.security_banner.setWordWrap(True)
        self.security_banner.setStyleSheet(
            "background: #1B2432; border: 1px solid #2B4568; border-radius: 6px; padding: 6px 8px; color: #93C5FD; font-size: 11px;"
        )
        right_col.addWidget(self.security_banner)

        btn_row = QHBoxLayout()
        self.save_btn = QPushButton("Save && Approve")
        self.save_btn.setObjectName("PrimaryBtn")
        self.save_btn.clicked.connect(self._save_and_approve)
        btn_row.addWidget(self.save_btn)

        self.retrust_btn = QPushButton("Re-trust File")
        self.retrust_btn.setObjectName("WarningBtn")
        self.retrust_btn.clicked.connect(self._retrust_script)
        self.retrust_btn.setVisible(False)
        btn_row.addWidget(self.retrust_btn)

        self.run_btn = QPushButton("Test Run")
        self.run_btn.setObjectName("SuccessBtn")
        self.run_btn.clicked.connect(self._test_run)
        btn_row.addWidget(self.run_btn)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("DangerBtn")
        self.stop_btn.clicked.connect(self._stop_run)
        btn_row.addWidget(self.stop_btn)

        self.clear_btn = QPushButton("Clear Key")
        self.clear_btn.clicked.connect(lambda: self.clear_requested.emit(self._slot_key))
        btn_row.addWidget(self.clear_btn)

        right_col.addLayout(btn_row)
        right_col.addStretch(1)
        root.addLayout(right_col, 2)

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
        self._slot_key = slot_key
        self._device_id = device_id
        self._page = page
        self._col = col
        self._row = row
        self._live_context = live_context
        self._snapshot = snapshot

        script: ScriptBindingModel | None = None
        if slot and slot.script_id:
            script = snapshot.scripts.get(slot.script_id)
        self._current_script = script
        self._action_type = slot.action_type if slot else "script.powershell"

        if script is not None:
            self.title_edit.setText(script.title or slot.title or script.name if slot else script.name)
            idx = self.runner_combo.findData(script.runner)
            if idx >= 0:
                self.runner_combo.setCurrentIndex(idx)
            c_idx = self.color_combo.findData(script.color or (slot.color if slot else "#2E8BFF"))
            if c_idx >= 0:
                self.color_combo.setCurrentIndex(c_idx)
            self.path_edit.setText(script.target_path)
            self.cwd_edit.setText(script.working_dir or "")
            self.args_edit.setPlainText("\n".join(script.args))
            self.timeout_spin.setValue(script.timeout_ms)
            self.confirm_cb.setChecked(script.require_confirm)
            self.concurrent_cb.setChecked(script.allow_concurrent)
            self.enabled_cb.setChecked(script.enabled)
            self.run_btn.setEnabled(True)
            self._update_security_banner(script)
        else:
            default_runner = _runner_from_action_type(self._action_type)
            idx = self.runner_combo.findData(default_runner)
            if idx >= 0:
                self.runner_combo.setCurrentIndex(idx)
            default_color = slot.color if slot and slot.color else "#2E8BFF"
            c_idx = self.color_combo.findData(default_color)
            if c_idx >= 0:
                self.color_combo.setCurrentIndex(c_idx)
            self.title_edit.setText(slot.title if slot and slot.title else "")
            self.path_edit.clear()
            self.cwd_edit.clear()
            self.args_edit.clear()
            self.timeout_spin.setValue(int(snapshot.policy.get("defaultTimeoutMs", 30000)))
            self.confirm_cb.setChecked(False)
            self.concurrent_cb.setChecked(False)
            self.enabled_cb.setChecked(True)
            self.run_btn.setEnabled(False)
            self.retrust_btn.setVisible(False)
            self.security_banner.setText("Draft key - choose a script file and click 'Save & Approve' to pin its SHA-256 hash.")
            self.security_banner.setStyleSheet(
                "background: #1B2432; border: 1px solid #2B4568; border-radius: 6px; padding: 6px 8px; color: #93C5FD; font-size: 11px;"
            )

    def _update_security_banner(self, script: ScriptBindingModel) -> None:
        actual = _compute_local_sha256(script.target_path)
        if actual is None:
            self.retrust_btn.setVisible(False)
            self.security_banner.setText(f"Missing target file on disk:\n{script.target_path}")
            self.security_banner.setStyleSheet(
                "background: #3A161A; border: 1px solid #7F1D1D; border-radius: 6px; padding: 6px 8px; color: #FCA5A5; font-size: 11px;"
            )
        elif actual != script.sha256:
            self.retrust_btn.setVisible(True)
            self.security_banner.setText(
                f"SHA-256 CHANGED ON DISK (Execution Blocked!)\nPinned: {script.sha256[:16]}...\nCurrent: {actual[:16]}..."
            )
            self.security_banner.setStyleSheet(
                "background: #362511; border: 1px solid #92400E; border-radius: 6px; padding: 6px 8px; color: #FCD34D; font-size: 11px;"
            )
        else:
            self.retrust_btn.setVisible(False)
            self.security_banner.setText(
                f"Trusted & Hash-Pinned (SHA-256: {script.sha256[:16]}...)\nApproved: {script.approved_at[:19].replace('T', ' ')}"
            )
            self.security_banner.setStyleSheet(
                "background: #143022; border: 1px solid #22543D; border-radius: 6px; padding: 6px 8px; color: #86EFAC; font-size: 11px;"
            )

    def _browse_script(self) -> None:
        runner = str(self.runner_combo.currentData() or "powershell")
        flt = RUNNER_FILE_FILTERS.get(runner, "All Files (*.*)")
        start_dir = str(Path(self.path_edit.text()).parent) if self.path_edit.text().strip() else str(Path.cwd())
        chosen, _ = QFileDialog.getOpenFileName(self, "Select Script or Executable", start_dir, flt)
        if chosen:
            self.path_edit.setText(chosen)
            if not self.title_edit.text().strip():
                self.title_edit.setText(Path(chosen).stem)

    def _browse_cwd(self) -> None:
        start_dir = self.cwd_edit.text().strip() or str(Path.cwd())
        chosen = QFileDialog.getExistingDirectory(self, "Select Working Directory", start_dir)
        if chosen:
            self.cwd_edit.setText(chosen)

    def _save_and_approve(self) -> None:
        target_path = self.path_edit.text().strip()
        if not target_path:
            QMessageBox.warning(self, "Missing Script Path", "Please choose a script or executable file first.")
            return
        runner = str(self.runner_combo.currentData() or "powershell")
        title = self.title_edit.text().strip() or Path(target_path).stem
        color = str(self.color_combo.currentData() or "#2E8BFF")
        args = [line for line in self.args_edit.toPlainText().splitlines() if line.strip() != ""]
        cwd = self.cwd_edit.text().strip() or None

        script_payload = {
            "id": self._current_script.id if self._current_script else None,
            "name": title,
            "runner": runner,
            "targetPath": target_path,
            "args": args,
            "workingDir": cwd,
            "timeoutMs": self.timeout_spin.value(),
            "requireConfirm": self.confirm_cb.isChecked(),
            "allowConcurrent": self.concurrent_cb.isChecked(),
            "enabled": self.enabled_cb.isChecked(),
            "title": title,
            "color": color,
        }

        def _after_approve(ok: bool, res: Any, err: str | None) -> None:
            if not ok or not isinstance(res, dict):
                QMessageBox.critical(self, "Policy Rejected Script", err or "Failed to approve script.")
                return
            script_id = res["id"]
            slot_payload = {
                "slotKey": self._slot_key,
                "deviceId": self._device_id,
                "page": self._page,
                "col": self._col,
                "row": self._row,
                "moduleId": "script_runner",
                "actionType": f"script.{runner}",
                "scriptId": script_id,
                "title": title,
                "color": color,
                "moduleConfig": {},
            }
            self.host.call_rpc(
                "set_slot",
                {"slot": slot_payload, "context": self._live_context or ""},
                lambda ok2, _r2, err2: self.host.notify(
                    f"Approved '{title}' and pinned SHA-256." if ok2 else (err2 or "Slot save failed.")
                ),
            )

        self.host.call_rpc("approve_script", {"script": script_payload}, _after_approve)

    def _retrust_script(self) -> None:
        if not self._current_script:
            return
        reply = QMessageBox.question(
            self,
            "Re-trust Modified File",
            f"The file on disk changed:\n{self._current_script.target_path}\n\n"
            "Have you inspected the changes and want to pin the new SHA-256 hash?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.host.call_rpc(
            "retrust_script",
            {"scriptId": self._current_script.id},
            lambda ok, _res, err: self.host.notify(
                "Script SHA-256 re-trusted." if ok else (err or "Failed to re-trust.")
            ),
        )

    def _test_run(self) -> None:
        if not self._current_script:
            return
        confirmed = False
        if self._current_script.require_confirm:
            reply = QMessageBox.question(
                self,
                "Confirm Script Execution",
                f"Run '{self._current_script.name}'?\n{self._current_script.target_path}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            confirmed = True
        self.host.append_console(f"--- Triggering '{self._current_script.name}' (GUI Test) ---")
        self.host.call_rpc(
            "test_run_script",
            {"scriptId": self._current_script.id, "confirmed": confirmed},
            self._on_test_run_result,
        )

    def _on_test_run_result(self, ok: bool, res: Any, err: str | None) -> None:
        if not ok:
            msg = err or "RPC execution error."
            self.host.append_console(msg, level="error")
            self.host.notify(msg)
            return
        if isinstance(res, dict) and not res.get("ok") and res.get("error"):
            msg = str(res["error"])
            if res.get("status") != "blocked":
                self.host.append_console(msg, level="error")
            self.host.notify(msg)

    def _stop_run(self) -> None:
        if not self._current_script:
            return
        self.host.call_rpc(
            "stop_run",
            {"scriptId": self._current_script.id},
            lambda ok, res, _err: self.host.notify(
                "Stop signal sent." if ok and isinstance(res, dict) and res.get("stopped") else "Script is not running."
            ),
        )


class ScriptRunnerModule(FeatureModule):
    """Modular Script Runner category providing PowerShell, Python, Node, EXE, and Batch actions."""

    module_id = "script_runner"
    category_name = "Script Runner"
    category_icon = ">_"
    category_order = 10

    def get_actions(self) -> list[ActionDefinition]:
        return [
            ActionDefinition(
                module_id=self.module_id,
                action_type="script.powershell",
                name="PowerShell Script",
                description="Run an approved, SHA-256 pinned .ps1 script using powershell.exe -File (shell=false).",
                badge_color="#2563EB",
                icon_glyph="PS>",
                default_config={"runner": "powershell"},
            ),
            ActionDefinition(
                module_id=self.module_id,
                action_type="script.python",
                name="Python Script",
                description="Run an approved, SHA-256 pinned .py script using Python without shell interpolation.",
                badge_color="#10B981",
                icon_glyph="PY",
                default_config={"runner": "python"},
            ),
            ActionDefinition(
                module_id=self.module_id,
                action_type="script.node",
                name="Node.js Script",
                description="Run an approved, SHA-256 pinned .js/.mjs script via Node.js.",
                badge_color="#22C55E",
                icon_glyph="JS",
                default_config={"runner": "node"},
            ),
            ActionDefinition(
                module_id=self.module_id,
                action_type="script.executable",
                name="Windows Executable",
                description="Launch an approved .exe binary directly via absolute canonical path (no PATH hijack).",
                badge_color="#8B5CF6",
                icon_glyph="EXE",
                default_config={"runner": "executable"},
            ),
            ActionDefinition(
                module_id=self.module_id,
                action_type="script.batch",
                name="Batch Script (.bat/.cmd)",
                description="Policy-guarded batch runner (disabled by default; blocks cmd metacharacters in args).",
                badge_color="#F59E0B",
                icon_glyph="BAT",
                default_config={"runner": "batch"},
            ),
        ]

    def create_inspector(self, host: HostContext, parent: QWidget | None = None) -> BaseInspectorWidget:
        return ScriptRunnerInspectorWidget(host, parent=parent)

    def build_key_preview(self, slot: SlotAssignmentModel, snapshot: BridgeSnapshot) -> KeyPreviewSpec:
        script = snapshot.scripts.get(slot.script_id or "") if slot.script_id else None
        if script is None:
            runner = _runner_from_action_type(slot.action_type)
            return KeyPreviewSpec(
                title=slot.title or "Configure...",
                glyph=RUNNER_GLYPHS.get(runner, ">_"),
                accent_color=slot.color or "#2E8BFF",
                status_badge="warning",
                tooltip="Draft action - select this key and click Save & Approve in the Property Inspector.",
            )

        glyph = RUNNER_GLYPHS.get(script.runner, ">_")
        title = slot.title or script.title or script.name
        accent = slot.color or script.color or "#2E8BFF"

        if snapshot.integrity_error or not script.enabled:
            badge = "blocked"
            tip = snapshot.integrity_error or "Script disabled"
        elif script.id in snapshot.active_script_ids:
            badge = "running"
            tip = f"Running: {script.target_path}"
        else:
            actual = _compute_local_sha256(script.target_path)
            if actual is None:
                badge = "blocked"
                tip = f"Missing file: {script.target_path}"
            elif snapshot.policy.get("strictHashVerification", True) and actual != script.sha256:
                badge = "warning"
                tip = f"Modified on disk! SHA-256 mismatch for {script.target_path}"
            elif script.require_confirm:
                badge = "confirm"
                tip = f"Confirm-gated ({script.runner}): {script.target_path}"
            else:
                badge = "trusted"
                tip = f"Verified ({script.runner}): {script.target_path}"

        return KeyPreviewSpec(
            title=title,
            glyph=glyph,
            accent_color=accent,
            status_badge=badge,
            tooltip=tip,
        )

    def on_key_triggered(self, slot: SlotAssignmentModel, snapshot: BridgeSnapshot, host: HostContext) -> None:
        if not slot.script_id:
            host.notify("Configure & approve a script in the Property Inspector first.")
            return
        script = snapshot.scripts.get(slot.script_id)
        if script is None:
            host.notify("Assigned script is missing from registry.")
            return
        confirmed = False
        if script.require_confirm:
            reply = QMessageBox.question(
                None,
                "Confirm Script Execution",
                f"Run '{script.name}'?\n{script.target_path}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            confirmed = True
        host.append_console(f"--- Triggering '{script.name}' (Deck Tile Test) ---")
        host.call_rpc(
            "test_run_script",
            {"scriptId": script.id, "confirmed": confirmed},
            lambda ok, res, err: (
                host.notify(err)
                if not ok and err
                else (
                    host.notify(str(res["error"]))
                    if isinstance(res, dict) and not res.get("ok") and res.get("error")
                    else None
                )
            ),
        )


def register_module(registry: ModuleRegistry) -> None:
    registry.register(ScriptRunnerModule())
