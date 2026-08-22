# 01 — Registry reads single-owned by the settings module

**What to build:** the 已安裝模型 registry has one read interface instead of three bouncing files. All registry reads — installed list, entry lookup, lookup-by-source, and a new is-installed predicate expressed through the existing lookup — live in the settings module beside the config shape and validation it already owns. The model manager's three pass-through relays are deleted; its consumers (the settings GUI, preset resolution) go through the settings module directly, as they already do for preset options. The model manager keeps what it genuinely owns — lifecycle mutation, catalog, search — unchanged, and both modules' docstrings name the split explicitly. The 模型管理 page and 模型 page behave exactly as today.

**Blocked by:** None — can start immediately.

**Status:** resolved

## Answer

Implemented on `main`. All registry reads live in the settings module — `installed_models`, `installed_entry`, `installed_for_source` (already present) plus a new `is_installed` predicate expressed through the existing lookup. The model manager's three pass-through relays (`installed`, `installed_entry`, `installed_for_source`) and its `is_installed` were deleted (model_manager.py); its consumers — the settings GUI (模型管理 page) and the preset-resolution path — read through settings directly. `ModelManager` keeps its lifecycle/catalog/search surface (`adopt_builtins`, `catalog`/`search`/`recommend`, `install`, `uninstall`, `can_uninstall`, `resolve_dir`) unchanged. Both module docstrings now state the ownership split. Registry reads are tested through the settings interface (test_settings_gui.py, test_model_manager.py) with temp settings files.

## Comments

- [x] All registry reads behind the settings module's interface, incl. the new `is_installed` predicate via the existing lookup
- [x] Model manager's three pass-through relays + `is_installed` deleted; consumers call the settings module directly
- [x] Model manager's lifecycle/catalog/search surface unchanged
- [x] Module docstrings state the ownership split (settings: shape + reads + preset resolution; manager: lifecycle + catalog + search)
- [x] Registry reads tested through the single interface with a temp settings file; GUI model-page tests resolve through one module

- [x] All registry reads behind the settings module's interface, incl. a new is-installed predicate expressed via the existing lookup
- [x] Model manager's three pass-through relays deleted; its consumers call the settings module directly
- [x] Model manager's lifecycle/catalog/search surface unchanged
- [x] Module docstrings state the ownership split (settings: shape + reads + preset resolution; manager: lifecycle + catalog + search)
- [x] Registry reads tested through the single interface with a temp settings file; GUI model-page tests resolve through one module