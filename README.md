# Stream Deck Safe Script Runner

<p align="center">
  <img src="assets/logo.png" alt="Stream Deck Safe Script Runner Logo" width="128" />
</p>

A modular Windows desktop GUI mimicking the **Elgato Stream Deck** application paired with an official **Elgato Stream Deck SDK (`@elgato/streamdeck` v3 / Node.js 24)** plugin for safely running local scripts and executables from Stream Deck button presses.

- **Project Showcase & Interactive Preview (GitHub Pages):** https://fettersbk.github.io/streamdeck-script-runner/
- **Repository:** https://github.com/fettersbk/streamdeck-script-runner
- **License:** [MIT](LICENSE)

## Architecture

- **`plugin/` — Official Elgato Stream Deck SDK Plugin (`com.scriptdeck.runner.sdPlugin`)**
  - Uses `@elgato/streamdeck` v3 (`SDKVersion: 3`, `Nodejs: 24`, `Software >= 7.1`).
  - Handles hardware/software button events (`onWillAppear`, `onWillDisappear`, `onDidReceiveSettings`, `onKeyDown`, `onKeyUp`) and live hardware device events (`streamDeck.devices`).
  - Embeds the authoritative **Script Security & Execution Engine** (`src/security/`) and **Authenticated Loopback IPC Server** (`src/bridge/ipc-server.ts`) on `127.0.0.1`.
  - Ships a standalone daemon build (`dist/standalone.js`) used automatically when the Elgato Stream Deck app is closed, handing off seamlessly if Stream Deck starts later.
- **`gui/` — Modular Desktop GUI (Python 3.12 + PyQt6)**
  - Mimics the Windows Elgato Stream Deck interface: top device/status bar, beveled hardware LCD key grid (`5x3`, `3x2`, `4x2`, `8x4`, or synced live from `streamDeck.devices`), circular page switcher, right-hand searchable collapsible Action Library, and bottom tabbed Property Inspector / Output Console / Security Audit Log.
  - **Modular Feature Extension API (`gui/scriptdeck_gui/core/module_api.py`)**: New capabilities are added by placing a module inside `gui/scriptdeck_gui/modules/` exporting `register_module(registry)`. Built-in modules:
    - `script_runner_module.py` — PowerShell (`.ps1`), Python (`.py`), Node.js (`.js`/`.mjs`), Windows Executables (`.exe`), and policy-guarded Batch (`.bat`/`.cmd`).
    - `system_utils_module.py` — Validated `http://`/`https://` website links and visual organizer labels.
- **`docs/` — Static GitHub Pages Site**
  - Deployed automatically via `.github/workflows/pages.yml` (`docs/index.html`, `docs/styles.css`, `docs/app.js`).

See [SECURITY.md](SECURITY.md) for the complete threat model and defensive controls.

## Quick Start for Friends (Windows 10/11)

**Prerequisites:** [Elgato Stream Deck 7.1+](https://www.elgato.com/downloads), [Node.js 24+](https://nodejs.org/), and [Python 3.12+](https://www.python.org/).

```powershell
git clone https://github.com/fettersbk/streamdeck-script-runner.git
cd streamdeck-script-runner
.\scripts\setup-friend.ps1
```

Then:
1. Open the Elgato Stream Deck app (restart it once if the **ScriptDeck Runner** category doesn't show immediately).
2. Drag **ScriptDeck Runner -> Run Safe Script** onto any Stream Deck key (leave it on `-- Sync from ScriptDeck Studio Slot --`).
3. Launch the GUI:
   ```powershell
   .\scripts\launch-gui.ps1
   ```
4. Drag an action from the right **Actions** sidebar onto a key, select a script (such as `examples/safe_scripts/hello_deck.ps1` or `system_info.py`), and click **Save & Approve** to pin its SHA-256 hash.

## Build, Validate & Package `.streamDeckPlugin`

```powershell
cd plugin
npm install
npm run build
npm run validate
npm run pack
```

`npm run pack` outputs a double-click installable `dist/com.scriptdeck.runner.streamDeckPlugin` archive.

## Running Tests

```powershell
# TypeScript Security Engine, SDK Action & Authenticated IPC tests
npm --prefix plugin test

# Python GUI Modularity & End-to-End Integration tests
python -m pytest -v tests/python/test_gui_and_modularity.py
```

## Appending New GUI Features

See [gui/scriptdeck_gui/modules/README_EXTENDING.md](gui/scriptdeck_gui/modules/README_EXTENDING.md) for the 3-step module extension guide.
