# 02 — Dictation controller module

**What to build:** the app's control loop (hotkey state, gesture→session→bubble framing, busy/paused rules, swallow/ignore decisions) collapses into one deep controller module behind a small feed-a-key-event interface, with session, gesture, bubble and notifier arriving as injected adapters. The Win32 hook in `whispertrad.py` becomes a thin adapter onto the controller; `main()` wires the controller once. The current global-rewriting tests in `test_whispertrad.py` retire in favour of controller tests that feed synthetic events and assert decisions + side effects.

**Blocked by:** 01 — hotkey chord module

**Status:** resolved

- [x] Controller module exposes one key-event interface taking injected session/gesture/bubble/decision adapters; owns `_hotkey_state`, `_paused`, busy handling, swallow/ignore and the locked-mode entry
- [x] `whispertrad.py`'s `handle_event` / `_dispatch` / `_enter_locked` regions and their module globals replaced by the controller; `hook_proc` and `main()` call in
- [x] `test_whispertrad.py` no longer rewrites six module globals to test the control loop; new controller tests cover press/up/double-tap/busy/paused/swallow through the interface
- [x] Bubble, tray, ready notification and GestureDetector wiring behave identically afterwards (existing Bubble tests stay green)

Done. New `controller.py` owns the control loop: `DictationController` holds the hotkey modifier state and the paused flag, cold-reads the settings snapshot per event, delegates the pure decision to `hotkey_decision.decide`, and applies actions to injected session / gesture / notify / bubble adapters (`handle_event` returns swallow=True for matched chords). Double-tap locked mode is `enter_locked` (discard trial audio, start locked stream, bubble `locked`). `whispertrad.py` keeps only a thin `handle_event` delegate plus the hook adapter; its `_hotkey_state` / `_paused` globals and `handle_event` / `_dispatch` / `_enter_locked` / `toggle_pause` / `hotkey_allowed` regions are deleted; `main()` wires the controller after the GestureDetector and the tray menu reads `_controller.paused` / calls `_controller.toggle_pause()`. The obsolete `HotkeyAdapterTest` (six module-global rewrites) and `PauseQuitTest` retire from `test_whispertrad.py`; new `test_controller.py` (13 tests) feeds synthetic key events through fakes and asserts gesture/session/bubble/notify side effects. Full suite 278 passed (+ previous), ruff clean on the new files.