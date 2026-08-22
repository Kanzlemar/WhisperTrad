# 01 — Hotkey chord module owns the chord vocabulary

**What to build:** one deep module holds every hotkey-chord fact — modifier VK→flag tables, the match rule, the flag-state updater on key events, and the Qt↔VK capture translation — so that understanding a chord no longer requires reading four modules. `hotkey_decision` consumes it instead of importing `settings`; the Settings GUI's `_QT_KEY_TO_VK` / `_VK_TO_QT_KEY` / `_VK_MODIFIER_FLAG` / `_HOTKEY_FLAG_LABELS` tables delete and route through it; `whispertrad`'s `_hotkey_state` default shape comes from it.

**Blocked by:** None — can start immediately

**Status:** resolved

## Answer

Done. New `hotkey_chord.py` owns every chord fact — modifier VK→flag tables (`MODIFIER_VKS`), the match rule (`match`), the modifier-state updater (`update_modifiers`), and the Qt capture translation (`QT_KEY_TO_VK` / `VK_TO_QT_KEY` / `QT_MODIFIER_VK`), all pure data + functions with no settings/Win32/Qt imports. `hotkey_decision` now imports `hotkey_chord` instead of `settings` and delegates both `_update_modifiers` and the match check to it. `settings.hotkey_match` remains as a thin delegate (load-bearing: `test_settings.py` imports it). The Settings GUI's four tables (`_QT_KEY_TO_VK` / `_VK_TO_QT_KEY` / `_VK_MODIFIER_FLAG` / `_HOTKEY_FLAG_LABELS`) and its `_modifier_vk` re-encoding are deleted; capture calls `hotkey_chord` functions. `whispertrad._hotkey_state` derives from `hotkey_chord.FLAG_NAMES`. New `test_hotkey_chord.py` (20 tests) covers the tables, updater, match and Qt translation; full suite 273 passed, ruff clean on the new files.

- [x] New module owns VK→flag tables (ctrl/alt/shift/win), the match predicate, the modifier-state updater, and the capture-labelling translation; pure data + pure functions, no settings import
- [x] `hotkey_decision.decide` and `_update_modifiers` delegate to the chord module (its existing test suite stays green unchanged)
- [x] Settings GUI capture tables replaced by chord-module calls; capture tests in `test_settings_gui.py` stay green
- [x] Duplicated tables deleted from `settings_gui.py`; no behaviour change for hook or capture