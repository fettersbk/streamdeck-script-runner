# Extending ScriptDeck Studio GUI with New Modules

`ModuleRegistry.discover_package("scriptdeck_gui.modules")` automatically loads every `.py` module placed in this directory (excluding `_`-prefixed files).

## How to add a new feature in 3 steps

1. Create a new file, e.g. `gui/scriptdeck_gui/modules/my_feature_module.py`.
2. Subclass:
   - `FeatureModule` (`module_id`, `category_name`, `get_actions()`, `create_inspector()`, `build_key_preview()`, optional `on_key_triggered()`, optional `create_drawer_tab()`)
   - `BaseInspectorWidget` (`load_slot(...)`)
3. Define `register_module(registry: ModuleRegistry) -> None` and call `registry.register(MyFeatureModule())`.

The Action Sidebar, Key Grid drag-and-drop, Property Inspector stack, and optional bottom drawer tabs automatically pick up your module with zero edits to `app.py` or core UI files.
