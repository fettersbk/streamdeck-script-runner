"""Custom-painted LCD keycap widget mimicking physical Elgato Stream Deck buttons."""

from __future__ import annotations

import json
from typing import Any

from PyQt6.QtCore import QMimeData, QPoint, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QDrag,
    QFont,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
)
from PyQt6.QtWidgets import QMenu, QWidget

from scriptdeck_gui.core.module_api import KeyPreviewSpec

MIME_ACTION = "application/x-scriptdeck-action"
MIME_SLOT = "application/x-scriptdeck-slot"


class KeyTileWidget(QWidget):
    """Interactive LCD key tile supporting selection, test-run, drag-drop, and live press highlight."""

    selected = pyqtSignal(int, int)
    triggered = pyqtSignal(int, int)
    action_dropped = pyqtSignal(int, int, dict)
    slot_swap_dropped = pyqtSignal(int, int, int, int)  # src_col, src_row, dst_col, dst_row
    clear_requested = pyqtSignal(int, int)
    retrust_requested = pyqtSignal(int, int)

    def __init__(self, col: int, row: int, size_px: int = 86, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.col = col
        self.row = row
        self._size_px = size_px
        self._is_selected = False
        self._is_pressed = False
        self._is_hover = False
        self._is_drop_target = False
        self._is_sdk_synced = False
        self._has_assignment = False
        self._drag_start_pos: QPoint | None = None
        self._preview = KeyPreviewSpec(
            title="",
            glyph="",
            accent_color="#23252D",
            status_badge="",
            tooltip=f"Empty key ({col}, {row}) - Drag an action here",
        )

        self.setFixedSize(size_px, size_px)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(self._preview.tooltip)

    def set_tile_size(self, size_px: int) -> None:
        self._size_px = size_px
        self.setFixedSize(size_px, size_px)
        self.update()

    def set_selected(self, selected: bool) -> None:
        if self._is_selected != selected:
            self._is_selected = selected
            self.update()

    def set_pressed(self, pressed: bool) -> None:
        if self._is_pressed != pressed:
            self._is_pressed = pressed
            self.update()

    def set_sdk_synced(self, synced: bool) -> None:
        if self._is_sdk_synced != synced:
            self._is_sdk_synced = synced
            self.update()

    def set_preview(self, has_assignment: bool, preview: KeyPreviewSpec) -> None:
        self._has_assignment = has_assignment
        self._preview = preview
        self.setToolTip(preview.tooltip or preview.title or f"Key ({self.col}, {self.row})")
        self.update()

    def enterEvent(self, event: Any) -> None:
        self._is_hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self._is_hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = event.pos()
            self.set_pressed(True)
            self.selected.emit(self.col, self.row)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_pressed(False)
            self._drag_start_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._has_assignment:
            self.triggered.emit(self.col, self.row)
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not (event.buttons() & Qt.MouseButton.LeftButton) or not self._has_assignment or not self._drag_start_pos:
            return
        if (event.pos() - self._drag_start_pos).manhattanLength() < 10:
            return
        self.set_pressed(False)
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(MIME_SLOT, json.dumps({"col": self.col, "row": self.row}).encode("utf-8"))
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.MoveAction)

    def contextMenuEvent(self, event: Any) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: #232329; border: 1px solid #3A3A44; padding: 4px; }"
            "QMenu::item { padding: 5px 14px; color: #E4E4E7; border-radius: 4px; }"
            "QMenu::item:selected { background: #0078D7; color: #FFFFFF; }"
        )
        if self._has_assignment:
            run_act = menu.addAction("Test Run Action")
            run_act.triggered.connect(lambda: self.triggered.emit(self.col, self.row))
            if self._preview.status_badge == "warning":
                trust_act = menu.addAction("Re-trust Modified File")
                trust_act.triggered.connect(lambda: self.retrust_requested.emit(self.col, self.row))
            menu.addSeparator()
            clear_act = menu.addAction("Clear Key")
            clear_act.triggered.connect(lambda: self.clear_requested.emit(self.col, self.row))
        else:
            empty_act = menu.addAction("Empty Slot (drag an action from sidebar)")
            empty_act.setEnabled(False)
        menu.exec(event.globalPos())

    def dragEnterEvent(self, event: Any) -> None:
        if event.mimeData().hasFormat(MIME_ACTION) or event.mimeData().hasFormat(MIME_SLOT):
            self._is_drop_target = True
            self.update()
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event: Any) -> None:
        self._is_drop_target = False
        self.update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: Any) -> None:
        self._is_drop_target = False
        self.update()
        mime = event.mimeData()
        if mime.hasFormat(MIME_ACTION):
            raw = bytes(mime.data(MIME_ACTION)).decode("utf-8")
            payload = json.loads(raw)
            self.action_dropped.emit(self.col, self.row, payload)
            event.acceptProposedAction()
        elif mime.hasFormat(MIME_SLOT):
            raw = bytes(mime.data(MIME_SLOT)).decode("utf-8")
            payload = json.loads(raw)
            src_col = int(payload["col"])
            src_row = int(payload["row"])
            if (src_col, src_row) != (self.col, self.row):
                self.slot_swap_dropped.emit(src_col, src_row, self.col, self.row)
            event.acceptProposedAction()

    def paintEvent(self, _event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())

        # Outer recessed socket
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#0B0B0E"))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 15.0, 15.0)

        inset = 4.5 if self._is_pressed else 3.0
        cap_rect = QRectF(inset, inset, w - inset * 2.0, h - inset * 2.0)

        # Keycap background gradient
        accent = QColor(self._preview.accent_color or "#22252E")
        if not self._has_assignment:
            grad = QLinearGradient(0, cap_rect.top(), 0, cap_rect.bottom())
            grad.setColorAt(0.0, QColor("#18191E"))
            grad.setColorAt(1.0, QColor("#111216"))
            p.setBrush(QBrush(grad))
        else:
            top_c = accent.darker(155)
            bot_c = accent.darker(250)
            grad = QLinearGradient(0, cap_rect.top(), 0, cap_rect.bottom())
            grad.setColorAt(0.0, top_c)
            grad.setColorAt(1.0, bot_c)
            p.setBrush(QBrush(grad))

        # Selection / hover / press border
        if self._is_drop_target:
            border_pen = QPen(QColor("#38BDF8"), 2.4)
        elif self._is_pressed:
            border_pen = QPen(QColor("#60A5FA"), 2.4)
        elif self._is_selected:
            border_pen = QPen(QColor("#2E8BFF"), 2.2)
        elif self._is_hover:
            border_pen = QPen(QColor("#4C4F5C"), 1.5)
        else:
            border_pen = QPen(QColor("#2A2C34"), 1.2)
        p.setPen(border_pen)
        p.drawRoundedRect(cap_rect, 12.0, 12.0)

        # Subtle top LCD glass sheen
        sheen = QLinearGradient(0, cap_rect.top(), 0, cap_rect.top() + cap_rect.height() * 0.45)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 24 if self._has_assignment else 10))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        sheen_path = QPainterPath()
        sheen_path.addRoundedRect(cap_rect.adjusted(1.5, 1.5, -1.5, -cap_rect.height() * 0.45), 10.0, 10.0)
        p.fillPath(sheen_path, QBrush(sheen))

        if self._has_assignment:
            # Icon glyph in upper/center region
            glyph_rect = QRectF(cap_rect.left() + 6, cap_rect.top() + 8, cap_rect.width() - 12, cap_rect.height() * 0.48)
            glyph_font = QFont("Segoe UI", max(11, int(self._size_px * 0.21)), QFont.Weight.Bold)
            p.setFont(glyph_font)
            p.setPen(accent.lighter(150))
            p.drawText(glyph_rect, Qt.AlignmentFlag.AlignCenter, self._preview.glyph)

            # Bottom title label with shadow for Stream Deck readability
            title_rect = QRectF(cap_rect.left() + 5, cap_rect.bottom() - cap_rect.height() * 0.38, cap_rect.width() - 10, cap_rect.height() * 0.34)
            title_font = QFont("Segoe UI", max(8, int(self._size_px * 0.105)), QFont.Weight.DemiBold)
            p.setFont(title_font)
            p.setPen(QColor(0, 0, 0, 200))
            p.drawText(
                title_rect.translated(1, 1),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom | Qt.TextFlag.TextWordWrap,
                self._preview.title,
            )
            p.setPen(QColor("#F4F4F5"))
            p.drawText(
                title_rect,
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom | Qt.TextFlag.TextWordWrap,
                self._preview.title,
            )
        else:
            # Subtle coordinate watermark for empty keys
            coord_font = QFont("Segoe UI", 8)
            p.setFont(coord_font)
            p.setPen(QColor("#383A44"))
            p.drawText(cap_rect, Qt.AlignmentFlag.AlignCenter, f"{self.col},{self.row}")

        # Corner security status badge (top-right)
        badge_colors = {
            "trusted": QColor("#22C55E"),
            "warning": QColor("#F59E0B"),
            "blocked": QColor("#EF4444"),
            "running": QColor("#38BDF8"),
            "confirm": QColor("#A855F7"),
        }
        badge_color = badge_colors.get(self._preview.status_badge)
        if badge_color is not None:
            p.setPen(QPen(QColor("#0F1115"), 1.5))
            p.setBrush(badge_color)
            p.drawEllipse(QPoint(int(cap_rect.right() - 10), int(cap_rect.top() + 10)), 4, 4)

        # Corner Stream Deck SDK live link dot (top-left)
        if self._is_sdk_synced:
            p.setPen(QPen(QColor("#0F1115"), 1.2))
            p.setBrush(QColor("#38BDF8"))
            p.drawEllipse(QPoint(int(cap_rect.left() + 10), int(cap_rect.top() + 10)), 3, 3)

        p.end()
