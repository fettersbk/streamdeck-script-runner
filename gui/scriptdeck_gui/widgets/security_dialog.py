"""Security Policy Center and Stream Deck Plugin Setup dialogs."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QGroupBox,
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

from scriptdeck_gui.core.models import BridgeSnapshot
from scriptdeck_gui.core.module_api import HostContext


class SecurityPolicyDialog(QDialog):
    """Modal Security Center exposing hash pinning, path guardrails, and tamper status."""

    def __init__(
        self,
        snapshot: BridgeSnapshot,
        host: HostContext,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("ScriptDeck Security Policy Center")
        self.resize(620, 560)
        self.host = host
        policy = snapshot.policy

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        if snapshot.integrity_error:
            alert_box = QGroupBox("REGISTRY TAMPER LOCKDOWN ACTIVE")
            alert_box.setStyleSheet("QGroupBox { border: 1px solid #EF4444; padding-top: 14px; color: #FCA5A5; }")
            a_lay = QVBoxLayout(alert_box)
            a_lbl = QLabel(snapshot.integrity_error)
            a_lbl.setWordWrap(True)
            a_lay.addWidget(a_lbl)
            reset_btn = QPushButton("Acknowledge & Re-Seal Registry HMAC")
            reset_btn.setObjectName("DangerBtn")
            reset_btn.clicked.connect(self._reset_tamper)
            a_lay.addWidget(reset_btn)
            layout.addWidget(alert_box)

        core_group = QGroupBox("Execution & Integrity Controls")
        form = QFormLayout(core_group)
        form.setSpacing(8)

        self.strict_hash_cb = QCheckBox("Verify pinned SHA-256 hash before every run (Recommended)")
        self.strict_hash_cb.setChecked(bool(policy.get("strictHashVerification", True)))
        form.addRow(self.strict_hash_cb)

        self.hmac_cb = QCheckBox("Require HMAC-SHA256 integrity seal on script registry (Recommended)")
        self.hmac_cb.setChecked(bool(policy.get("requireHmacIntegrity", True)))
        form.addRow(self.hmac_cb)

        self.no_unc_cb = QCheckBox("Block UNC / network share scripts (\\\\server\\share)")
        self.no_unc_cb.setChecked(not bool(policy.get("allowUncPaths", False)))
        form.addRow(self.no_unc_cb)

        self.no_rel_cb = QCheckBox("Block relative script paths (require canonical absolute paths)")
        self.no_rel_cb.setChecked(not bool(policy.get("allowRelativePaths", False)))
        form.addRow(self.no_rel_cb)

        self.allow_batch_cb = QCheckBox(
            "Allow Windows Batch scripts (.bat / .cmd) [Higher Risk - invokes cmd.exe]"
        )
        self.allow_batch_cb.setChecked(bool(policy.get("allowBatchScripts", False)))
        form.addRow(self.allow_batch_cb)

        shell_lbl = QLabel("Always Disabled (shell: false / spawn argv-only)")
        shell_lbl.setStyleSheet("color: #4ADE80; font-weight: 600;")
        form.addRow("Raw Shell Execution:", shell_lbl)

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(500, 3600000)
        self.timeout_spin.setSingleStep(1000)
        self.timeout_spin.setSuffix(" ms")
        self.timeout_spin.setValue(int(policy.get("defaultTimeoutMs", 30000)))
        form.addRow("Default Timeout:", self.timeout_spin)

        self.debounce_spin = QSpinBox()
        self.debounce_spin.setRange(0, 10000)
        self.debounce_spin.setSingleStep(50)
        self.debounce_spin.setSuffix(" ms")
        self.debounce_spin.setValue(int(policy.get("debounceMs", 150)))
        form.addRow("Hardware Debounce:", self.debounce_spin)

        self.confirm_spin = QSpinBox()
        self.confirm_spin.setRange(1000, 15000)
        self.confirm_spin.setSingleStep(500)
        self.confirm_spin.setSuffix(" ms")
        self.confirm_spin.setValue(int(policy.get("confirmWindowMs", 4000)))
        form.addRow("Double-Press Confirm Window:", self.confirm_spin)

        layout.addWidget(core_group)

        paths_group = QGroupBox("Allowed Interpreters & Blocked Untrusted Directories")
        p_form = QFormLayout(paths_group)
        interpreters = policy.get("allowedInterpreters") or {}

        self.ps_input = QLineEdit(str(interpreters.get("powershell") or ""))
        self.py_input = QLineEdit(str(interpreters.get("python") or ""))
        self.node_input = QLineEdit(str(interpreters.get("node") or ""))
        p_form.addRow("PowerShell Binary:", self.ps_input)
        p_form.addRow("Python Binary:", self.py_input)
        p_form.addRow("Node.js Binary:", self.node_input)

        self.blocked_dirs = QPlainTextEdit("\n".join(policy.get("blockedDirectoryPatterns") or []))
        self.blocked_dirs.setMaximumHeight(95)
        p_form.addRow("Blocked Path Patterns:", self.blocked_dirs)
        layout.addWidget(paths_group)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Save Security Policy")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._save_policy)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    def _reset_tamper(self) -> None:
        reply = QMessageBox.warning(
            self,
            "Reset Registry HMAC Seal",
            "Only reset the HMAC seal if you inspected registry.json and verified every approved script is yours.\n\nRe-seal registry now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.host.call_rpc("reset_tamper_lockdown", {}, self._on_reset_done)

    def _on_reset_done(self, ok: bool, _res: Any, err: str | None) -> None:
        if ok:
            QMessageBox.information(self, "Security Policy", "Registry HMAC seal restored.")
            self.accept()
        else:
            QMessageBox.critical(self, "Error", err or "Failed to reset HMAC seal.")

    def _save_policy(self) -> None:
        patterns = [line.strip() for line in self.blocked_dirs.toPlainText().splitlines() if line.strip()]
        patch = {
            "strictHashVerification": self.strict_hash_cb.isChecked(),
            "requireHmacIntegrity": self.hmac_cb.isChecked(),
            "allowUncPaths": not self.no_unc_cb.isChecked(),
            "allowRelativePaths": not self.no_rel_cb.isChecked(),
            "allowBatchScripts": self.allow_batch_cb.isChecked(),
            "defaultTimeoutMs": self.timeout_spin.value(),
            "debounceMs": self.debounce_spin.value(),
            "confirmWindowMs": self.confirm_spin.value(),
            "blockedDirectoryPatterns": patterns,
            "allowedInterpreters": {
                "powershell": self.ps_input.text().strip() or None,
                "python": self.py_input.text().strip() or None,
                "node": self.node_input.text().strip() or None,
            },
        }
        self.host.call_rpc("update_policy", {"policy": patch}, self._on_saved)

    def _on_saved(self, ok: bool, _res: Any, err: str | None) -> None:
        if ok:
            self.host.notify("Security policy updated.")
            self.accept()
        else:
            QMessageBox.critical(self, "Policy Update Failed", err or "Could not update policy.")


class PluginSetupDialog(QDialog):
    """Guides and manages linking the .sdPlugin bundle into Elgato Stream Deck."""

    def __init__(self, snapshot: BridgeSnapshot, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Elgato Stream Deck SDK Plugin Setup")
        self.resize(600, 380)

        repo_root = Path(__file__).resolve().parents[3]
        self.sd_plugin_dir = repo_root / "plugin" / "com.scriptdeck.runner.sdPlugin"
        appdata = Path(os.environ.get("APPDATA", ""))
        self.installed_path = appdata / "Elgato" / "StreamDeck" / "Plugins" / "com.scriptdeck.runner.sdPlugin"

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        info = QLabel(
            "ScriptDeck Runner ships an official @elgato/streamdeck SDK v3 plugin (Node.js 24).\n"
            "Link it into the Elgato Stream Deck Windows app so physical Stream Deck button presses "
            "trigger your verified scripts and light up keys in real time."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        form = QFormLayout()
        form.addRow("Plugin Bundle:", QLabel(str(self.sd_plugin_dir)))
        self.link_status_lbl = QLabel()
        self._refresh_link_status()
        form.addRow("Stream Deck Install:", self.link_status_lbl)
        form.addRow("Current Bridge Mode:", QLabel(snapshot.mode))
        layout.addLayout(form)

        guide = QPlainTextEdit(
            "Usage with Elgato Stream Deck on Windows:\n"
            "1. Click 'Link Plugin to Stream Deck' below (runs `streamdeck link`).\n"
            "2. Restart the Elgato Stream Deck app if it doesn't appear immediately.\n"
            "3. Drag 'ScriptDeck Runner -> Run Safe Script' onto any button in Stream Deck.\n"
            "4. Leave the action on 'Sync from ScriptDeck Studio Slot' (or pick a script ID).\n"
            "5. Assign & approve scripts right here in ScriptDeck Studio!"
        )
        guide.setReadOnly(True)
        guide.setMaximumHeight(130)
        layout.addWidget(guide)

        btn_row = QHBoxLayout()
        link_btn = QPushButton("Link Plugin to Stream Deck")
        link_btn.setObjectName("PrimaryBtn")
        link_btn.clicked.connect(self._link_plugin)

        validate_btn = QPushButton("Validate Manifest")
        validate_btn.clicked.connect(self._validate_plugin)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)

        btn_row.addWidget(link_btn)
        btn_row.addWidget(validate_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _refresh_link_status(self) -> None:
        if self.installed_path.exists():
            self.link_status_lbl.setText(f"Linked at {self.installed_path}")
            self.link_status_lbl.setStyleSheet("color: #4ADE80; font-weight: 600;")
        else:
            self.link_status_lbl.setText("Not linked yet")
            self.link_status_lbl.setStyleSheet("color: #FBBF24; font-weight: 600;")

    def _run_cli(self, npm_script: str) -> tuple[int, str]:
        plugin_dir = self.sd_plugin_dir.parent
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(
            ["npm.cmd" if os.name == "nt" else "npm", "run", npm_script],
            cwd=str(plugin_dir),
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=creationflags,
        )
        output = (proc.stdout + "\n" + proc.stderr).strip()
        return proc.returncode, output

    def _link_plugin(self) -> None:
        code, out = self._run_cli("link")
        self._refresh_link_status()
        if code == 0:
            QMessageBox.information(
                self,
                "Plugin Linked",
                f"Stream Deck plugin linked successfully.\n\n{out}\n\nIf Stream Deck is open, restart it once if the category doesn't appear automatically.",
            )
        else:
            QMessageBox.warning(self, "Link Output", out or f"Exited with code {code}")

    def _validate_plugin(self) -> None:
        code, out = self._run_cli("validate")
        if code == 0:
            QMessageBox.information(self, "Validation Passed", out or "Plugin manifest and assets validated.")
        else:
            QMessageBox.warning(self, "Validation Failed", out or f"Exited with code {code}")
