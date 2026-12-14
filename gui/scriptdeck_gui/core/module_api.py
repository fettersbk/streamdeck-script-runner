"""Modular feature extension API for ScriptDeck Studio GUI.

To append a new feature in the future:
1. Create a Python module inside `scriptdeck_gui/modules/`.
2. Subclass `FeatureModule` and `BaseInspectorWidget`.
3. Expose `register_module(registry)` in that file.
The GUI automatically discovers it at startup and adds its category to the Action Sidebar,
key renderer support, and custom Property Inspector panel.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QWidget

if TYPE_CHECKING:
    from scriptdeck_gui.core.models import BridgeSnapshot, SlotAssignmentModel


@dataclass(frozen=True)
class ActionDefinition:
    """Describes an assignable action displayed in the right-hand Action Library."""

    module_id: str
    action_type: str
    name: str
    description: str
    badge_color: str = "#2E8BFF"
    icon_glyph: str = ">_"
    default_config: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class KeyPreviewSpec:
    """Visual summary rendered onto a virtual Stream Deck LCD key tile."""

    title: str
    glyph: str
    accent_color: str
    status_badge: str = ""  # "", "trusted", "warning", "blocked", "running", "confirm"
    tooltip: str = ""


class HostContext:
    """Controlled facade passed to feature modules to interact with the backend RPC and UI."""

    def __init__(
        self,
        rpc_caller: Callable[[str, dict[str, Any] | None, Callable[[bool, Any, str | None], None] | None], None],
        log_append: Callable[[str, str], None],
        status_notifier: Callable[[str], None],
    ) -> None:
        self._rpc_caller = rpc_caller
        self._log_append = log_append
        self._status_notifier = status_notifier

    def call_rpc(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        callback: Callable[[bool, Any, str | None], None] | None = None,
    ) -> None:
        """Send an authenticated RPC command to the local security/SDK bridge."""
        self._rpc_caller(method, params, callback)

    def append_console(self, text: str, level: str = "info") -> None:
        """Append a message to the GUI Output Console."""
        self._log_append(text, level)

    def notify(self, message: str) -> None:
        """Display a brief status message."""
        self._status_notifier(message)


class BaseInspectorWidget(QWidget):
    """Base class for modular Property Inspector panels rendered in the bottom drawer."""

    clear_requested = pyqtSignal(str)
    status_message = pyqtSignal(str)

    def __init__(self, host: HostContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.host = host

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
        """Populate inspector controls for the selected deck slot."""
        raise NotImplementedError


class FeatureModule(ABC):
    """Abstract contract for modular GUI features and action categories."""

    module_id: str
    category_name: str
    category_icon: str = ">"
    category_order: int = 100

    @abstractmethod
    def get_actions(self) -> list[ActionDefinition]:
        """Return all actions belonging to this module's sidebar category."""

    @abstractmethod
    def create_inspector(self, host: HostContext, parent: QWidget | None = None) -> BaseInspectorWidget:
        """Create the Property Inspector widget used when this module's action is selected."""

    @abstractmethod
    def build_key_preview(
        self,
        slot: SlotAssignmentModel,
        snapshot: BridgeSnapshot,
    ) -> KeyPreviewSpec:
        """Compute LCD tile preview appearance and trust badge for an assigned slot."""

    def on_key_triggered(
        self,
        slot: SlotAssignmentModel,
        snapshot: BridgeSnapshot,
        host: HostContext,
    ) -> None:
        """Handle clicking/testing an assigned key in the GUI."""
        _ = (slot, snapshot, host)

    def create_drawer_tab(
        self,
        host: HostContext,
        parent: QWidget | None = None,
    ) -> tuple[str, QWidget] | None:
        """Optional hook to append an extra tab into the bottom console/drawer area."""
        _ = (host, parent)
        return None
