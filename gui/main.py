"""Application entry point for ScriptDeck Studio GUI."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PyQt6.QtWidgets import QApplication

# Ensure gui/ directory is importable regardless of current working directory.
GUI_ROOT = Path(__file__).resolve().parent
if str(GUI_ROOT) not in sys.path:
    sys.path.insert(0, str(GUI_ROOT))

from scriptdeck_gui.app import ScriptDeckMainWindow, load_stylesheet


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("ScriptDeck Studio")
    app.setStyle("Fusion")
    qss = load_stylesheet()
    if qss:
        app.setStyleSheet(qss)

    state_dir = os.environ.get("SCRIPTDECK_HOME")
    window = ScriptDeckMainWindow(state_dir=state_dir)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
