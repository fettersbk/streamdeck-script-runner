"""Data models and hardware layout presets for ScriptDeck Studio."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class DeviceLayoutPreset:
    """Hardware layout definition mimicking Elgato Stream Deck models."""

    preset_id: str
    name: str
    columns: int
    rows: int


DEFAULT_DEVICE_PRESETS: list[DeviceLayoutPreset] = [
    DeviceLayoutPreset("mk2", "Stream Deck MK.2 (5x3)", 5, 3),
    DeviceLayoutPreset("mini", "Stream Deck Mini (3x2)", 3, 2),
    DeviceLayoutPreset("neo", "Stream Deck Neo (4x2)", 4, 2),
    DeviceLayoutPreset("xl", "Stream Deck XL (8x4)", 8, 4),
]


@dataclass
class LiveDeviceModel:
    id: str
    name: str
    type: int
    columns: int
    rows: int
    is_connected: bool


@dataclass
class LiveKeyModel:
    context: str
    device_id: str
    device_name: str
    col: int
    row: int
    script_id: str | None = None
    title: str | None = None
    is_pressed: bool = False


@dataclass
class ScriptBindingModel:
    id: str
    name: str
    runner: str
    target_path: str
    args: list[str] = field(default_factory=list)
    working_dir: str | None = None
    timeout_ms: int = 30000
    require_confirm: bool = False
    allow_concurrent: bool = False
    extra_env: dict[str, str] = field(default_factory=dict)
    sha256: str = ""
    approved_at: str = ""
    enabled: bool = True
    title: str | None = None
    color: str | None = None
    icon: str | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ScriptBindingModel:
        return cls(
            id=str(raw.get("id", "")),
            name=str(raw.get("name", "")),
            runner=str(raw.get("runner", "powershell")),
            target_path=str(raw.get("targetPath", "")),
            args=[str(a) for a in raw.get("args", [])],
            working_dir=raw.get("workingDir"),
            timeout_ms=int(raw.get("timeoutMs", 30000)),
            require_confirm=bool(raw.get("requireConfirm", False)),
            allow_concurrent=bool(raw.get("allowConcurrent", False)),
            extra_env={str(k): str(v) for k, v in raw.get("extraEnv", {}).items()},
            sha256=str(raw.get("sha256", "")),
            approved_at=str(raw.get("approvedAt", "")),
            enabled=bool(raw.get("enabled", True)),
            title=raw.get("title"),
            color=raw.get("color"),
            icon=raw.get("icon"),
        )


@dataclass
class SlotAssignmentModel:
    slot_key: str
    device_id: str
    page: int
    col: int
    row: int
    module_id: str
    action_type: str
    script_id: str | None = None
    title: str | None = None
    color: str | None = None
    icon: str | None = None
    module_config: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> SlotAssignmentModel:
        return cls(
            slot_key=str(raw.get("slotKey", "")),
            device_id=str(raw.get("deviceId", "default")),
            page=int(raw.get("page", 0)),
            col=int(raw.get("col", 0)),
            row=int(raw.get("row", 0)),
            module_id=str(raw.get("moduleId", "script_runner")),
            action_type=str(raw.get("actionType", "script.powershell")),
            script_id=raw.get("scriptId"),
            title=raw.get("title"),
            color=raw.get("color"),
            icon=raw.get("icon"),
            module_config=dict(raw.get("moduleConfig") or {}),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "slotKey": self.slot_key,
            "deviceId": self.device_id,
            "page": self.page,
            "col": self.col,
            "row": self.row,
            "moduleId": self.module_id,
            "actionType": self.action_type,
            "scriptId": self.script_id,
            "title": self.title,
            "color": self.color,
            "icon": self.icon,
            "moduleConfig": self.module_config,
        }


@dataclass
class BridgeSnapshot:
    mode: str = "disconnected"
    integrity_error: str | None = None
    policy: dict[str, Any] = field(default_factory=dict)
    scripts: dict[str, ScriptBindingModel] = field(default_factory=dict)
    slots: dict[str, SlotAssignmentModel] = field(default_factory=dict)
    active_script_ids: set[str] = field(default_factory=set)
    devices: list[LiveDeviceModel] = field(default_factory=list)
    live_keys: list[LiveKeyModel] = field(default_factory=list)
    audit_log: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def from_payload(cls, data: dict[str, Any]) -> BridgeSnapshot:
        scripts = {
            sid: ScriptBindingModel.from_dict(val)
            for sid, val in (data.get("scripts") or {}).items()
        }
        slots = {
            skey: SlotAssignmentModel.from_dict(val)
            for skey, val in (data.get("slots") or {}).items()
        }
        devices = [
            LiveDeviceModel(
                id=str(d.get("id", "")),
                name=str(d.get("name", "Stream Deck")),
                type=int(d.get("type", 0)),
                columns=int(d.get("columns", 5)),
                rows=int(d.get("rows", 3)),
                is_connected=bool(d.get("isConnected", True)),
            )
            for d in (data.get("devices") or [])
        ]
        live_keys = [
            LiveKeyModel(
                context=str(k.get("context", "")),
                device_id=str(k.get("deviceId", "")),
                device_name=str(k.get("deviceName", "")),
                col=int(k.get("col", 0)),
                row=int(k.get("row", 0)),
                script_id=k.get("scriptId"),
                title=k.get("title"),
                is_pressed=bool(k.get("isPressed", False)),
            )
            for k in (data.get("liveKeys") or [])
        ]
        return cls(
            mode=str(data.get("mode", "standalone")),
            integrity_error=data.get("integrityError"),
            policy=dict(data.get("policy") or {}),
            scripts=scripts,
            slots=slots,
            active_script_ids=set(data.get("activeScriptIds") or []),
            devices=devices,
            live_keys=live_keys,
            audit_log=list(data.get("auditLog") or []),
        )
