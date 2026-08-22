# 02 — hook_proc becomes a thin adapter

**What to build:** the Win32 hook callback stops containing policy. It only decodes the ctypes key event, cold-reads the settings file exactly as today, feeds the decision module from ticket 01, and applies the returned action (dispatch to gesture/session, swallow, or fall through) — owning the modifier-state storage between events. Every hotkey behaviour (tap, hold-to-talk, double-tap lock, busy swallow, paused mute) feels identical to today because the decision rules don't change, they just move.

**Blocked by:** 01 — Pure hotkey decision module

**Status:** resolved

## Answer

`hook_proc` is now a thin Win32 adapter: it only decodes the `KBDLLHOOKSTRUCT` into `(kind, vk)` and delegates to `handle_event`, which cold-reads the settings file exactly as before, feeds `hotkey_decision.decide`, owns the `_hotkey_state` storage between events, and applies the action via `_dispatch` (press_down → gesture + return 1; press_up → gesture + fall through; swallow → "Still processing" notify + return 1; ignore → fall through). `HotkeyAdapterTest` in `test_whispertrad.py` drives `handle_event` with fakes for the gesture/session and a fake settings read — covering press_down, press_up, busy swallow, paused mute, partial chord, and adapter-owned modifier state.

## Comments

- [x] Callback contains no decision rules — decode, cold-read, decide via module, apply
- [x] Adapter owns the modifier-state storage between events; no module globals
- [x] Smoke tests of the wiring with fakes for the gesture/session and settings read: each action dispatches to the right target
- [x] Every hotkey behaviour unchanged (spot-check tap, hold, double-tap lock, busy swallow, paused mute)

- [x] Callback contains no decision rules — decode, cold-read, decide via module, apply
- [x] Adapter owns the modifier-state storage between events; no module globals
- [x] Smoke tests of the wiring with fakes for the gesture/session and settings read: each action dispatches to the right target
- [x] Every hotkey behaviour unchanged (spot-check tap, hold, double-tap lock, busy swallow, paused mute)