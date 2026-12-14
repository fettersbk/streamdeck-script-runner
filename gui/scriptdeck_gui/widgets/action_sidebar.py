"""Right-hand Action Library sidebar mimicking Elgato Stream Deck on Windows."""

from __future__ import annotations

import json
from typing import Any

from PyQt6.QtCore import QMimeData, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QDrag, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QFrame,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from scriptdeck_gui.core.module_api import ActionDefinition
from scriptdeck_gui.core.module_registry import ModuleRegistry
from scriptdeck_gui.widgets.key_tile import MIME_ACTION


def _build_action_badge_icon(color_hex: str, glyph: str) -> QIcon:
    pix = QPixmap(26, 26)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    c = QColor(color_hex)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(c.darker(140))
    p.drawRoundedRect(1, 1, 24, 24, 6, 6)
    p.setPen(QColor("#FFFFFF"))
    p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
    p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, glyph[:3])
    p.end()
    return QIcon(pix)


class DraggableActionList(QListWidget):
    """QListWidget emitting MIME_ACTION drag payloads onto DeckCanvas key tiles."""

    action_activated = pyqtSignal(dict)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ActionList")
        self.setDragEnabled(True)
        self.setIconSize(QSize(26, 26))
        self.setSpacing(2)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.itemDoubleClicked.connect(self._on_double_click)

    def _on_double_click(self, item: QListWidgetItem) -> None:
        payload = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(payload, dict):
            self.action_activated.emit(payload)

    def startDrag(self, _supported_actions: Any) -> None:
        item = self.currentItem()
        if item is None:
            return
        payload = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(payload, dict):
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(MIME_ACTION, json.dumps(payload).encode("utf-8"))
        drag.setMimeData(mime)
        drag.setPixmap(item.icon().pixmap(28, 28))
        drag.exec(Qt.DropAction.CopyAction)


class ActionSidebarWidget(QFrame):
    """Collapsible, searchable Action Library populated dynamically from ModuleRegistry."""

    action_assign_requested = pyqtSignal(dict)

    def __init__(self, registry: ModuleRegistry, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ActionSidebar")
        self.setFixedWidth(300)
        self.registry = registry
        self._sections: list[tuple[QPushButton, DraggableActionList, list[ActionDefinition]]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QWidget()
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(12, 12, 12, 10)
        header_layout.setSpacing(8)

        title = QLabel("Actions")
        title.setStyleSheet("font-size: 13px; font-weight: 700; color: #F4F4F5;")
        header_layout.addWidget(title)

        self.search_input = QLineEdit()
        self.search_input.setObjectName("SidebarSearch")
        self.search_input.setPlaceholderText("Search actions & modules...")
        self.search_input.textChanged.connect(self._apply_filter)
        header_layout.addWidget(self.search_input)
        layout.addWidget(header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet("background: transparent;")

        self.list_container = QWidget()
        self.list_container.setStyleSheet("background: transparent;")
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(0, 0, 0, 12)
        self.list_layout.setSpacing(0)

        self.scroll.setWidget(self.list_container)
        layout.addWidget(self.scroll, 1)

        footer = QLabel("Drag an action onto a key or double-click to assign")
        footer.setStyleSheet("color: #71717A; font-size: 11px; padding: 8px 12px; border-top: 1px solid #2C2C34;")
        footer.setWordWrap(True)
        layout.addWidget(footer)

        self.rebuild_modules()

    def rebuild_modules(self) -> None:
        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._sections.clear()

        for mod in self.registry.modules_sorted():
            actions = mod.get_actions()
            btn = QPushButton(f"▾  {mod.category_name}")
            btn.setProperty("class", "CategoryHeader")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)

            list_widget = DraggableActionList()
            list_widget.action_activated.connect(self.action_assign_requested.emit)
            for act in actions:
                item = QListWidgetItem(_build_action_badge_icon(act.badge_color, act.icon_glyph), act.name)
                item.setToolTip(act.description)
                item.setData(
                    Qt.ItemDataRole.UserRole,
                    {
                        "moduleId": act.module_id,
                        "actionType": act.action_type,
                        "name": act.name,
                        "badgeColor": act.badge_color,
                        "iconGlyph": act.icon_glyph,
                        "defaultConfig": act.default_config,
                    },
                )
                list_widget.addItem(item)
            list_widget.setFixedHeight(max(36, len(actions) * 38 + 8))

            btn.clicked.connect(lambda _=False, b=btn, lw=list_widget, cname=mod.category_name: self._toggle_section(b, lw, cname))
            self.list_layout.addWidget(btn)
            self.list_layout.addWidget(list_widget)
            self._sections.append((btn, list_widget, actions))

        self.list_layout.addStretch(1)

    def _toggle_section(self, btn: QPushButton, lw: DraggableActionList, name: str) -> None:
        visible = not lw.isVisible()
        lw.setVisible(visible)
        btn.setText(f"{'▾' if visible else '▸'}  {name}")

    def _apply_filter(self, text: str) -> None:
        query = text.strip().lower()
        for btn, lw, _actions in self._sections:
            visible_count = 0
            for idx in range(lw.count()):
                item = lw.item(idx)
                payload = item.data(Qt.ItemDataRole.UserRole) or {}
                haystack = f"{item.text()} {item.toolTip()} {payload.get('actionType', '')}".lower()
                matches = not query or query in haystack
                item.setHidden(not matches)
                if matches:
                    visible_count += 1
            show_section = visible_count > 0
            btn.setVisible(show_section)
            lw.setVisible(show_section)
            lw.setFixedHeight(max(36, visible_count * 38 + 8))
