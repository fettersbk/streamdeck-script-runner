"""Hardware-style Stream Deck canvas widget with dynamic key grid and page switcher."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from scriptdeck_gui.core.models import BridgeSnapshot, SlotAssignmentModel
from scriptdeck_gui.core.module_api import KeyPreviewSpec
from scriptdeck_gui.core.module_registry import ModuleRegistry
from scriptdeck_gui.widgets.key_tile import KeyTileWidget


class DeckCanvasWidget(QWidget):
    """Centers the beveled Stream Deck hardware frame and manages key grid + pages."""

    slot_selected = pyqtSignal(int, int)
    slot_triggered = pyqtSignal(int, int)
    action_dropped = pyqtSignal(int, int, dict)
    slot_swap_dropped = pyqtSignal(int, int, int, int)
    slot_clear_requested = pyqtSignal(int, int)
    slot_retrust_requested = pyqtSignal(int, int)
    page_changed = pyqtSignal(int)

    def __init__(self, registry: ModuleRegistry, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DeckStage")
        self.registry = registry
        self.columns = 5
        self.rows = 3
        self.current_page = 0
        self.page_count = 3
        self.selected_coord: tuple[int, int] = (0, 0)
        self.tiles: dict[tuple[int, int], KeyTileWidget] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 16)
        root.setSpacing(16)
        root.addStretch(1)

        # Beveled Hardware Chassis
        chassis_row = QHBoxLayout()
        chassis_row.addStretch(1)

        self.chassis = QFrame()
        self.chassis.setObjectName("HardwareChassis")
        chassis_layout = QVBoxLayout(self.chassis)
        chassis_layout.setContentsMargins(24, 16, 24, 24)
        chassis_layout.setSpacing(14)

        self.chassis_header = QLabel("ELGATO  •  STREAM DECK")
        self.chassis_header.setObjectName("ChassisLabel")
        self.chassis_header.setAlignment(Qt.AlignmentFlag.AlignCenter)
        chassis_layout.addWidget(self.chassis_header)

        self.grid_widget = QWidget()
        self.grid_layout = QGridLayout(self.grid_widget)
        self.grid_layout.setContentsMargins(0, 0, 0, 0)
        self.grid_layout.setSpacing(14)
        chassis_layout.addWidget(self.grid_widget, alignment=Qt.AlignmentFlag.AlignCenter)

        chassis_row.addWidget(self.chassis)
        chassis_row.addStretch(1)
        root.addLayout(chassis_row)

        # Page Bar beneath chassis (mirrors Stream Deck Windows)
        self.page_bar = QHBoxLayout()
        self.page_bar.setSpacing(8)
        root.addLayout(self.page_bar)
        root.addStretch(1)

        self._rebuild_grid()
        self._rebuild_page_bar()

    def set_dimensions(self, columns: int, rows: int, device_label: str = "STREAM DECK") -> None:
        self.chassis_header.setText(f"ELGATO  •  {device_label.upper()}")
        if (columns, rows) != (self.columns, self.rows):
            self.columns = max(1, columns)
            self.rows = max(1, rows)
            if self.selected_coord[0] >= self.columns or self.selected_coord[1] >= self.rows:
                self.selected_coord = (0, 0)
            self._rebuild_grid()

    def _rebuild_grid(self) -> None:
        for tile in self.tiles.values():
            tile.setParent(None)
            tile.deleteLater()
        self.tiles.clear()

        tile_px = 68 if self.columns >= 8 or self.rows >= 4 else 88
        self.grid_layout.setSpacing(10 if tile_px < 80 else 14)

        for r in range(self.rows):
            for c in range(self.columns):
                tile = KeyTileWidget(c, r, size_px=tile_px, parent=self.grid_widget)
                tile.selected.connect(self._on_tile_selected)
                tile.triggered.connect(self.slot_triggered.emit)
                tile.action_dropped.connect(self.action_dropped.emit)
                tile.slot_swap_dropped.connect(self.slot_swap_dropped.emit)
                tile.clear_requested.connect(self.slot_clear_requested.emit)
                tile.retrust_requested.connect(self.slot_retrust_requested.emit)
                tile.set_selected((c, r) == self.selected_coord)
                self.grid_layout.addWidget(tile, r, c)
                self.tiles[(c, r)] = tile

    def _on_tile_selected(self, col: int, row: int) -> None:
        self.select_coord(col, row)
        self.slot_selected.emit(col, row)

    def select_coord(self, col: int, row: int) -> None:
        self.selected_coord = (col, row)
        for coord, tile in self.tiles.items():
            tile.set_selected(coord == self.selected_coord)

    def _rebuild_page_bar(self) -> None:
        while self.page_bar.count():
            item = self.page_bar.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        self.page_bar.addStretch(1)

        prev_btn = QPushButton("<")
        prev_btn.setProperty("class", "PageBtn")
        prev_btn.setToolTip("Previous page")
        prev_btn.clicked.connect(lambda: self.set_page(max(0, self.current_page - 1)))
        self.page_bar.addWidget(prev_btn)

        for idx in range(self.page_count):
            btn = QPushButton(str(idx + 1))
            btn.setProperty("class", "PageBtn")
            btn.setProperty("active", "true" if idx == self.current_page else "false")
            btn.clicked.connect(lambda _=False, p=idx: self.set_page(p))
            self.page_bar.addWidget(btn)

        next_btn = QPushButton(">")
        next_btn.setProperty("class", "PageBtn")
        next_btn.setToolTip("Next page")
        next_btn.clicked.connect(lambda: self.set_page(min(self.page_count - 1, self.current_page + 1)))
        self.page_bar.addWidget(next_btn)

        add_btn = QPushButton("+")
        add_btn.setProperty("class", "PageBtn")
        add_btn.setToolTip("Add page")
        add_btn.clicked.connect(self._add_page)
        self.page_bar.addWidget(add_btn)

        self.page_bar.addStretch(1)

    def set_page(self, page_idx: int) -> None:
        if 0 <= page_idx < self.page_count and page_idx != self.current_page:
            self.current_page = page_idx
            self._rebuild_page_bar()
            self.page_changed.emit(page_idx)

    def _add_page(self) -> None:
        if self.page_count < 10:
            self.page_count += 1
            self.current_page = self.page_count - 1
            self._rebuild_page_bar()
            self.page_changed.emit(self.current_page)

    def set_key_pressed_visual(self, col: int, row: int, pressed: bool) -> None:
        tile = self.tiles.get((col, row))
        if tile is not None:
            tile.set_pressed(pressed)

    def refresh_tiles(self, device_id: str, snapshot: BridgeSnapshot) -> None:
        live_coords: dict[tuple[int, int], bool] = {}
        for lk in snapshot.live_keys:
            if lk.device_id == device_id or device_id == "default":
                live_coords[(lk.col, lk.row)] = lk.is_pressed

        for (col, row), tile in self.tiles.items():
            tile.set_sdk_synced((col, row) in live_coords)
            if (col, row) in live_coords:
                tile.set_pressed(live_coords[(col, row)])

            slot = self._resolve_slot(device_id, col, row, snapshot)
            if slot is None:
                tile.set_preview(
                    False,
                    KeyPreviewSpec(
                        title="",
                        glyph="",
                        accent_color="#23252D",
                        status_badge="",
                        tooltip=f"Empty key ({col}, {row}) - Drag an action from the right sidebar",
                    ),
                )
                continue

            mod = self.registry.get_module(slot.module_id)
            if mod is not None:
                preview = mod.build_key_preview(slot, snapshot)
            else:
                preview = KeyPreviewSpec(
                    title=slot.title or slot.action_type,
                    glyph="?",
                    accent_color="#4B5563",
                    status_badge="warning",
                    tooltip=f"Unknown module: {slot.module_id}",
                )
            tile.set_preview(True, preview)

    def _resolve_slot(
        self,
        device_id: str,
        col: int,
        row: int,
        snapshot: BridgeSnapshot,
    ) -> SlotAssignmentModel | None:
        exact = f"{device_id}:{self.current_page}:{col},{row}"
        if exact in snapshot.slots:
            return snapshot.slots[exact]
        fallback = f"default:{self.current_page}:{col},{row}"
        return snapshot.slots.get(fallback)
