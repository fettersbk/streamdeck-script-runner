"""Bottom tabbed workspace hosting Property Inspector, Output Console, Audit Log, and module tabs."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from scriptdeck_gui.core.module_api import HostContext
from scriptdeck_gui.core.module_registry import ModuleRegistry
from scriptdeck_gui.widgets.inspector_panel import InspectorPanelWidget


class BottomDrawerWidget(QFrame):
    """Tabbed bottom panel keeping Stream Deck inspector + security/output visibility clean."""

    refresh_audit_requested = pyqtSignal()

    def __init__(
        self,
        registry: ModuleRegistry,
        host: HostContext,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("BottomDrawer")
        self.setMinimumHeight(255)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        # Tab 0: Modular Property Inspector
        self.inspector = InspectorPanelWidget(registry, host, parent=self)
        self.tabs.addTab(self.inspector, "Property Inspector")

        # Tab 1: Script Output Console
        console_page = QWidget()
        c_layout = QVBoxLayout(console_page)
        c_layout.setContentsMargins(10, 8, 10, 8)
        c_layout.setSpacing(6)

        c_bar = QHBoxLayout()
        self.console_status = QLabel("Idle")
        self.console_status.setStyleSheet("color: #9CA3AF; font-size: 11px;")
        c_bar.addWidget(self.console_status)
        c_bar.addStretch(1)
        clear_btn = QPushButton("Clear Output")
        clear_btn.clicked.connect(self.clear_console)
        c_bar.addWidget(clear_btn)
        c_layout.addLayout(c_bar)

        self.console_output = QPlainTextEdit()
        self.console_output.setReadOnly(True)
        self.console_output.setFont(QFont("Consolas", 10))
        self.console_output.setMaximumBlockCount(3000)
        c_layout.addWidget(self.console_output, 1)
        self.tabs.addTab(console_page, "Output Console")

        # Tab 2: Security Audit Log
        audit_page = QWidget()
        a_layout = QVBoxLayout(audit_page)
        a_layout.setContentsMargins(10, 8, 10, 8)
        a_layout.setSpacing(6)

        a_bar = QHBoxLayout()
        a_info = QLabel("Append-only security & execution decisions recorded by the ScriptDeck engine")
        a_info.setStyleSheet("color: #9CA3AF; font-size: 11px;")
        a_bar.addWidget(a_info)
        a_bar.addStretch(1)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_audit_requested.emit)
        a_bar.addWidget(refresh_btn)
        a_layout.addLayout(a_bar)

        self.audit_table = QTableWidget(0, 5)
        self.audit_table.setHorizontalHeaderLabels(["Time", "Decision", "Trigger", "Script", "Details"])
        self.audit_table.setAlternatingRowColors(True)
        self.audit_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.audit_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.audit_table.verticalHeader().setVisible(False)
        header = self.audit_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        a_layout.addWidget(self.audit_table, 1)
        self.tabs.addTab(audit_page, "Security Audit Log")

        # Optional extension tabs from discovered FeatureModules
        for mod in registry.modules_sorted():
            extra_tab = mod.create_drawer_tab(host, parent=self)
            if extra_tab is not None:
                tab_title, tab_widget = extra_tab
                self.tabs.addTab(tab_widget, tab_title)

    def clear_console(self) -> None:
        self.console_output.clear()
        self.console_status.setText("Cleared")

    def append_console(self, text: str, level: str = "info") -> None:
        prefix = ""
        if level == "error":
            prefix = "[ERR] "
        elif level == "security":
            prefix = "[SECURITY] "
        clean = text.rstrip("\r\n")
        if not clean:
            return
        self.console_output.appendPlainText(f"{prefix}{clean}")

    def set_console_status(self, status_text: str) -> None:
        self.console_status.setText(status_text)

    def focus_console(self) -> None:
        self.tabs.setCurrentIndex(1)

    def focus_inspector(self) -> None:
        self.tabs.setCurrentIndex(0)

    def populate_audit_log(self, events: list[dict[str, Any]]) -> None:
        self.audit_table.setRowCount(0)
        for evt in events[:150]:
            self._insert_audit_row(evt, at_top=False)

    def prepend_audit_event(self, evt: dict[str, Any]) -> None:
        self._insert_audit_row(evt, at_top=True)
        while self.audit_table.rowCount() > 200:
            self.audit_table.removeRow(self.audit_table.rowCount() - 1)

    def _insert_audit_row(self, evt: dict[str, Any], at_top: bool) -> None:
        row_idx = 0 if at_top else self.audit_table.rowCount()
        self.audit_table.insertRow(row_idx)

        ts = str(evt.get("timestamp", ""))[:19].replace("T", " ")
        decision = str(evt.get("decision", ""))
        trigger = str(evt.get("triggerSource", ""))
        script_name = str(evt.get("scriptName") or evt.get("scriptId") or "-")
        details = str(evt.get("details", ""))

        items = [
            QTableWidgetItem(ts),
            QTableWidgetItem(decision),
            QTableWidgetItem(trigger),
            QTableWidgetItem(script_name),
            QTableWidgetItem(details),
        ]
        if decision.startswith("BLOCKED") or decision in ("AUTH_FAILURE", "FAILED"):
            items[1].setForeground(QColor("#F87171"))
        elif decision in ("EXECUTED", "APPROVED", "ALLOWED"):
            items[1].setForeground(QColor("#4ADE80"))
        elif decision in ("CONFIRM_REQUIRED", "STOPPED", "POLICY_UPDATED", "REVOKED"):
            items[1].setForeground(QColor("#FBBF24"))

        for col_idx, item in enumerate(items):
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.audit_table.setItem(row_idx, col_idx, item)
