# 01 — Pure hotkey decision module

**What to build:** the app's core decision — "does this Ctrl+Win down/up sequence record → transcribe → deliver, does the busy guard swallow the key, when does the gesture get a press_up" — becomes a pure testable function. It takes a key event kind, virtual-key code, modifier state, hotkey config and busy/paused flags, and returns exactly one action (`press_down` / `press_up` / `swallow` / `ignore`) plus the updated modifier state. Every rule currently living inside the Win32 callback moves behind it, including the hotkey-match gating, the busy-guard swallow with its "Still processing" notification, and the asymmetric press_up rule (a base-key release fires press_up even when the full chord isn't held). No Win32, no file, no globals.

**Blocked by:** None — can start immediately.

**Status:** resolved

## Answer

Implemented as the pure `hotkey_decision` module (`hotkey_decision.py`). `decide(event_kind, vk, mods, hotkey_cfg, busy, paused)` returns `(action, updated_mods)` where action ∈ `press_down` / `press_up` / `swallow` / `ignore`. Every rule that lived in the Win32 callback moved behind it — modifier tracking (ctrl/alt/shift/win from the vk), full-chord matching via `settings.hotkey_match`, the busy-guard swallow, the asymmetric bare-base-key `press_up`, and the paused mute. No Win32, no file, no globals; the input mods dict is never mutated. `test_hotkey_decision.py` (12 tests) drives synthetic down/up sequences across configured and default hotkeys, busy/idle, paused/unpaused, full chord vs bare base-key release — current behaviour is the contract.

## Comments

- [x] Decision module takes (event kind, vk, modifier state, hotkey config, busy, paused) and returns action + updated state
- [x] Exhaustive tests with synthetic events: down/up sequences, configured and default hotkeys, busy and idle, paused and unpaused, full chord vs bare base-key release — current behaviour is the contract
- [x] Busy-guard swallow rule pinned; press_up asymmetry pinned
- [x] No Win32, file I/O or globals reach the decision module; no existing caller changes yet

- [x] Decision module takes (event kind, vk, modifier state, hotkey config, busy, paused) and returns action + updated state
- [x] Exhaustive tests with synthetic events: down/up sequences, configured and default hotkeys, busy and idle, paused and unpaused, full chord vs bare base-key release — current behaviour is the contract
- [x] Busy-guard swallow rule pinned; press_up asymmetry pinned
- [x] No Win32, file I/O or globals reach the decision module; no existing caller changes yet