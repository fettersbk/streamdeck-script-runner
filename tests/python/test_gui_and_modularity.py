"""Tests for GUI modularity, Stream Deck-like widgets, and authenticated IPC integration."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pytest
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

REPO_ROOT = Path(__file__).resolve().parents[2]
GUI_ROOT = REPO_ROOT / "gui"
if str(GUI_ROOT) not in sys.path:
    sys.path.insert(0, str(GUI_ROOT))

from scriptdeck_gui.app import ScriptDeckMainWindow
from scriptdeck_gui.core.models import BridgeSnapshot, SlotAssignmentModel
from scriptdeck_gui.core.module_api import (
    ActionDefinition,
    BaseInspectorWidget,
    FeatureModule,
    HostContext,
    KeyPreviewSpec,
)
from scriptdeck_gui.core.module_registry import ModuleRegistry


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _pump_events_until(predicate, timeout_s: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.03)
    return False


class _DummyInspector(BaseInspectorWidget):
    def __init__(self, host: HostContext, parent: QWidget | None = None) -> None:
        super().__init__(host, parent)
        self.label = QLabel("Dummy Module Inspector", self)

    def load_slot(self, slot_key, device_id, page, col, row, slot, snapshot, live_context=None):
        self.label.setText(f"Loaded {slot_key}")


class _DummyFeatureModule(FeatureModule):
    module_id = "dummy_ext"
    category_name = "Future Extensions"
    category_order = 99

    def get_actions(self) -> list[ActionDefinition]:
        return [
            ActionDefinition(
                module_id=self.module_id,
                action_type="dummy.ping",
                name="Custom Future Action",
                description="Proves new modules plug directly into sidebar, canvas, and inspector.",
                badge_color="#EC4899",
                icon_glyph="EXT",
            )
        ]

    def create_inspector(self, host: HostContext, parent: QWidget | None = None) -> BaseInspectorWidget:
        return _DummyInspector(host, parent=parent)

    def build_key_preview(self, slot: SlotAssignmentModel, snapshot: BridgeSnapshot) -> KeyPreviewSpec:
        return KeyPreviewSpec(
            title=slot.title or "Future",
            glyph="EXT",
            accent_color="#EC4899",
            status_badge="trusted",
        )

    def create_drawer_tab(self, host: HostContext, parent: QWidget | None = None) -> tuple[str, QWidget] | None:
        return ("Custom Tab", QLabel("Extension Drawer", parent))


def test_module_registry_discovery_and_extension(qapp: QApplication) -> None:
    registry = ModuleRegistry()
    loaded = registry.discover_package("scriptdeck_gui.modules")
    assert "scriptdeck_gui.modules.script_runner_module" in loaded
    assert "scriptdeck_gui.modules.system_utils_module" in loaded
    assert registry.resolve_action("script.powershell") is not None
    assert registry.resolve_action("util.open_url") is not None

    # Register a new dynamic module and verify clean integration
    registry.register(_DummyFeatureModule())
    mod, action = registry.resolve_action("dummy.ping")
    assert mod.category_name == "Future Extensions"
    assert action.name == "Custom Future Action"


def test_gui_end_to_end_ipc_approval_execution_and_tamper_block(qapp: QApplication) -> None:
    # Place fixture state and script outside Windows Temp (which security policy explicitly blocks!).
    fixture_root = REPO_ROOT / "tests" / ".tmp_gui_e2e"
    fixture_root.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(dir=fixture_root))
    state_dir = work_dir / "state"
    sample_script = work_dir / "sample_check.py"
    sample_script.write_text('print("GUI_E2E_OK")\n', encoding="utf-8")

    win = ScriptDeckMainWindow(state_dir=str(state_dir))
    try:
        connected = _pump_events_until(lambda: win.snapshot.mode == "standalone", timeout_s=10.0)
        assert connected, "GUI failed to connect to standalone Node.js security engine"

        # Verify Stream Deck MK.2 (5x3) layout default
        assert win.deck_canvas.columns == 5
        assert win.deck_canvas.rows == 3
        assert len(win.deck_canvas.tiles) == 15

        # Drop a Python Script action onto key (1, 1)
        win._on_action_dropped(
            1,
            1,
            {
                "moduleId": "script_runner",
                "actionType": "script.python",
                "name": "Sample Check",
                "badgeColor": "#10B981",
            },
        )
        assigned = _pump_events_until(
            lambda: "default:0:1,1" in win.snapshot.slots,
            timeout_s=5.0,
        )
        assert assigned

        # Configure and approve the script via the modular ScriptRunnerInspectorWidget
        inspector = win.bottom_drawer.inspector._inspectors["script_runner"]
        inspector.title_edit.setText("Run Check")
        inspector.path_edit.setText(str(sample_script))
        inspector._save_and_approve()

        approved = _pump_events_until(
            lambda: len(win.snapshot.scripts) == 1 and win.snapshot.slots["default:0:1,1"].script_id is not None,
            timeout_s=5.0,
        )
        assert approved

        # Verify tile shows trusted badge & title
        tile = win.deck_canvas.tiles[(1, 1)]
        assert tile._preview.title == "Run Check"
        assert tile._preview.status_badge == "trusted"

        # Execute via GUI Test Run and wait until process completes
        inspector._test_run()
        ran = _pump_events_until(
            lambda: (
                "GUI_E2E_OK" in win.bottom_drawer.console_output.toPlainText()
                and not win.snapshot.active_script_ids
                and "Last run: executed" in win.bottom_drawer.console_status.text()
            ),
            timeout_s=6.0,
        )
        assert ran

        # Tamper with script on disk -> preview switches to warning & execution is blocked!
        sample_script.write_text('print("TAMPERED")\n', encoding="utf-8")
        win._refresh_view()
        assert win.deck_canvas.tiles[(1, 1)]._preview.status_badge == "warning"

        inspector._test_run()
        blocked = _pump_events_until(
            lambda: "SHA-256 mismatch" in win.bottom_drawer.console_output.toPlainText(),
            timeout_s=5.0,
        )
        assert blocked
        assert any(evt.get("decision") == "BLOCKED_HASH_MISMATCH" for evt in win.snapshot.audit_log)
    finally:
        win.close()
        QCoreApplication.processEvents()
        shutil.rmtree(work_dir, ignore_errors=True)
        if fixture_root.exists() and not any(fixture_root.iterdir()):
            fixture_root.rmdir()
