# 02 — GUI save() applies the autostart switch

**What to build:** toggling 開機自啟動 on the 一般 page actually does something. The window's save path collects the switch like every other value, persists the flag, and applies it to the Run key through the autostart seam from ticket 01. When the settings window opens, the switch's initial state reflects the registry's actual state, so the GUI never lies about start-at-login — and saving any other settings never flips it unexpectedly. A registry failure surfaces in the debug log rather than crashing the settings window.

**Blocked by:** 01 — start_at_login setting + idempotent autostart apply

**Status:** resolved

## Answer

Implemented. `save()` collects the 一般-page switch like every other value, persists `general.start_at_login`, then calls `autostart.apply_intent` — so saving installs/removes the Run key only when the intent differs from what is actually installed. The window's construction now sets the switch from the applied state (`autostart.is_enabled()`, falling back to the persisted intent on registry error) so the GUI never lies about start-at-login, and a registry failure during save surfaces as an `InfoBar.error` while `save()` still finishes and the settings persist. Wrap-up closed two gaps the original commit left open: the switch read the persisted intent instead of the applied state, and no test exercised the `save()` path. New `AutostartSwitchSaveTest` (fake Run key + temp settings file, offscreen window) pins: toggle-on installs the key and persists the flag; toggle-off removes it; saving with the flag unchanged never touches the Run key; the switch reflects the applied registry state on open; and a registry failure on save keeps the window usable.

## Comments

- [x] `save()` reads the switch, persists the flag, and installs/removes the Run key accordingly (fake registry + temp settings file end-to-end)
- [x] Window construction sets the switch from the current applied state (`is_enabled()`, intent fallback)
- [x] Saving with the flag unchanged never touches the Run key
- [x] Registry failure during save is surfaced and the settings still persist; the window stays usable

- [ ] `save()` reads the switch, persists the flag, and installs/removes the Run key accordingly (fake registry + temp settings file end-to-end)
- [ ] Window construction sets the switch from the current registry state
- [ ] Saving with the flag unchanged never touches the Run key
- [ ] Registry failure during save lands in the debug log; the window stays usable