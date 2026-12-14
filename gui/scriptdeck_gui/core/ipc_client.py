"""Authenticated loopback WebSocket IPC client and standalone engine lifecycle manager."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import uuid
from pathlib import Path
from typing import Any, Callable

import websockets
from PyQt6.QtCore import QThread, pyqtSignal

from scriptdeck_gui.core.models import BridgeSnapshot


def resolve_state_dir(override: str | None = None) -> Path:
    if override:
        return Path(override).resolve()
    env_dir = os.environ.get("SCRIPTDECK_HOME")
    if env_dir:
        return Path(env_dir).resolve()
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local_app_data) / "ScriptDeck"
    return Path.home() / ".scriptdeck"


def default_standalone_script() -> Path:
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / "plugin" / "dist" / "standalone.js"


class BridgeClient(QThread):
    """Connects to the live Stream Deck plugin IPC bridge, falling back to standalone daemon."""

    snapshot_received = pyqtSignal(object)  # BridgeSnapshot
    event_received = pyqtSignal(str, object)  # event_name, payload
    connection_changed = pyqtSignal(str, str)  # status ("connected"|"connecting"|"error"), mode
    rpc_completed = pyqtSignal(str, bool, object, str)  # req_id, ok, result, error

    def __init__(
        self,
        state_dir: str | None = None,
        standalone_script: Path | None = None,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.state_dir = resolve_state_dir(state_dir)
        self.standalone_script = standalone_script or default_standalone_script()
        self._stop_requested = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ws: Any = None
        self._standalone_proc: subprocess.Popen[str] | None = None
        self._pending_callbacks: dict[str, Callable[[bool, Any, str | None], None]] = {}
        self._current_mode = "disconnected"
        self._current_port = 0

    def send_rpc(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        callback: Callable[[bool, Any, str | None], None] | None = None,
    ) -> str:
        req_id = str(uuid.uuid4())
        if callback is not None:
            self._pending_callbacks[req_id] = callback
        if self._loop is None or not self._loop.is_running():
            if callback is not None:
                self._pending_callbacks.pop(req_id, None)
                callback(False, None, "IPC loop is not running.")
            return req_id

        payload = json.dumps({"id": req_id, "method": method, "params": params or {}})

        async def _dispatch() -> None:
            if self._ws is None:
                self.rpc_completed.emit(req_id, False, None, "Not connected to local ScriptDeck bridge.")
                return
            try:
                await self._ws.send(payload)
            except Exception as exc:
                self.rpc_completed.emit(req_id, False, None, str(exc))

        self._loop.call_soon_threadsafe(lambda: asyncio.create_task(_dispatch()))
        return req_id

    def dispatch_callback(self, req_id: str, ok: bool, result: Any, error: str) -> None:
        cb = self._pending_callbacks.pop(req_id, None)
        if cb is not None:
            cb(ok, result, error or None)

    def stop(self) -> None:
        self._stop_requested = True
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._close_ws_nowait)
        self._terminate_standalone()

    def _close_ws_nowait(self) -> None:
        if self._ws is not None:
            asyncio.create_task(self._ws.close())

    def _terminate_standalone(self) -> None:
        proc = self._standalone_proc
        self._standalone_proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _read_bridge_info(self) -> dict[str, Any] | None:
        bridge_file = self.state_dir / "bridge.json"
        if not bridge_file.exists():
            return None
        try:
            return json.loads(bridge_file.read_text(encoding="utf-8"))
        except Exception:
            return None

    def _read_auth_token(self) -> str | None:
        key_file = self.state_dir / "ipc-auth.key"
        if not key_file.exists():
            return None
        token = key_file.read_text(encoding="utf-8").strip()
        return token if len(token) == 64 else None

    def _ensure_standalone_started(self) -> int | None:
        if self._standalone_proc is not None and self._standalone_proc.poll() is None:
            info = self._read_bridge_info()
            if info and info.get("pid") == self._standalone_proc.pid:
                return int(info["port"])
        if not self.standalone_script.exists():
            return None

        env = os.environ.copy()
        env["SCRIPTDECK_HOME"] = str(self.state_dir)
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.Popen(
            ["node", str(self.standalone_script)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            creationflags=creationflags,
        )
        self._standalone_proc = proc
        if proc.stdout is None:
            return None
        line = proc.stdout.readline().strip()
        if not line:
            return None
        try:
            ready = json.loads(line)
            return int(ready["port"])
        except Exception:
            return None

    def run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._client_loop())
        finally:
            self._terminate_standalone()
            self._loop.close()

    async def _client_loop(self) -> None:
        while not self._stop_requested:
            self.connection_changed.emit("connecting", self._current_mode)
            bridge = self._read_bridge_info()
            token = self._read_auth_token()

            target_port: int | None = None
            target_mode = "standalone"

            if bridge and token:
                target_port = int(bridge.get("port", 0))
                target_mode = str(bridge.get("mode", "standalone"))
            else:
                target_port = self._ensure_standalone_started()
                token = self._read_auth_token()
                target_mode = "standalone"

            if not target_port or not token:
                self.connection_changed.emit("error", "unavailable")
                await asyncio.sleep(1.5)
                continue

            try:
                uri = f"ws://127.0.0.1:{target_port}"
                async with websockets.connect(
                    uri,
                    additional_headers={"Authorization": f"Bearer {token}"},
                    origin=None,
                    proxy=None,
                    open_timeout=3,
                    ping_interval=15,
                    ping_timeout=10,
                ) as ws:
                    self._ws = ws
                    self._current_port = target_port
                    self._current_mode = target_mode
                    self.connection_changed.emit("connected", target_mode)

                    monitor_task = asyncio.create_task(self._watch_streamdeck_handoff())
                    try:
                        async for raw in ws:
                            if self._stop_requested:
                                break
                            self._handle_incoming(raw)
                    finally:
                        monitor_task.cancel()
                        self._ws = None
            except Exception:
                self._ws = None
                # Bridge info might be stale (e.g. Stream Deck exited); fall back to standalone on next loop.
                if target_mode == "streamdeck-plugin":
                    self._ensure_standalone_started()
                else:
                    self._terminate_standalone()
                    self._ensure_standalone_started()
                await asyncio.sleep(0.8)

    async def _watch_streamdeck_handoff(self) -> None:
        """If running standalone and Stream Deck plugin later starts, switch seamlessly."""
        while not self._stop_requested and self._ws is not None:
            await asyncio.sleep(2.5)
            if self._current_mode != "standalone":
                continue
            info = self._read_bridge_info()
            if info and info.get("mode") == "streamdeck-plugin" and int(info.get("port", 0)) != self._current_port:
                self._terminate_standalone()
                if self._ws is not None:
                    await self._ws.close()
                return

    def _handle_incoming(self, raw: str | bytes) -> None:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")
        try:
            msg = json.loads(raw)
        except Exception:
            return
        msg_type = msg.get("type")
        if msg_type == "event":
            event = str(msg.get("event", ""))
            payload = msg.get("payload")
            if event in ("hello", "stateChanged") and isinstance(payload, dict):
                state_dict = payload.get("state") if event == "hello" else payload
                if isinstance(state_dict, dict):
                    snap = BridgeSnapshot.from_payload(state_dict)
                    self._current_mode = snap.mode
                    self.connection_changed.emit("connected", snap.mode)
                    self.snapshot_received.emit(snap)
            else:
                self.event_received.emit(event, payload)
        elif msg_type == "response":
            req_id = str(msg.get("id", ""))
            ok = bool(msg.get("ok", False))
            result = msg.get("result")
            error = str(msg.get("error") or "")
            self.rpc_completed.emit(req_id, ok, result, error)
