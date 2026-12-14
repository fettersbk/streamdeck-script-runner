"""Auto-discovery registry for modular GUI feature plugins."""

from __future__ import annotations

import importlib
import logging
import pkgutil
from typing import Iterable

from scriptdeck_gui.core.module_api import ActionDefinition, FeatureModule

logger = logging.getLogger(__name__)


class ModuleRegistry:
    """Stores discovered FeatureModule instances and indexes their actions."""

    def __init__(self) -> None:
        self._modules: dict[str, FeatureModule] = {}
        self._action_index: dict[str, tuple[FeatureModule, ActionDefinition]] = {}
        self.load_errors: list[str] = []

    def register(self, module: FeatureModule) -> None:
        if module.module_id in self._modules:
            raise ValueError(f"Duplicate feature module id: {module.module_id}")
        self._modules[module.module_id] = module
        for action in module.get_actions():
            if action.action_type in self._action_index:
                raise ValueError(f"Duplicate action_type '{action.action_type}' from module '{module.module_id}'")
            self._action_index[action.action_type] = (module, action)

    def get_module(self, module_id: str) -> FeatureModule | None:
        return self._modules.get(module_id)

    def resolve_action(self, action_type: str) -> tuple[FeatureModule, ActionDefinition] | None:
        return self._action_index.get(action_type)

    def modules_sorted(self) -> list[FeatureModule]:
        return sorted(self._modules.values(), key=lambda m: (m.category_order, m.category_name.lower()))

    def all_actions(self) -> list[ActionDefinition]:
        result: list[ActionDefinition] = []
        for mod in self.modules_sorted():
            result.extend(mod.get_actions())
        return result

    def discover_package(self, package_name: str = "scriptdeck_gui.modules") -> list[str]:
        """Discover and register all modules exporting `register_module(registry)`."""
        loaded: list[str] = []
        pkg = importlib.import_module(package_name)
        pkg_paths: Iterable[str] = getattr(pkg, "__path__", [])
        for _, mod_name, is_pkg in sorted(pkgutil.iter_modules(pkg_paths), key=lambda item: item[1]):
            if is_pkg or mod_name.startswith("_"):
                continue
            fqname = f"{package_name}.{mod_name}"
            try:
                py_mod = importlib.import_module(fqname)
                register_fn = getattr(py_mod, "register_module", None)
                if callable(register_fn):
                    register_fn(self)
                    loaded.append(fqname)
            except Exception as exc:  # pragma: no cover - defensive isolation for future plugins
                msg = f"Failed to load feature module '{fqname}': {exc}"
                logger.exception(msg)
                self.load_errors.append(msg)
        return loaded
