# Issue 01 — Deepen DictationController

Status: resolved

Absorb `hotkey_decision` logic and `GestureDetector` state machine into `controller.py`. Expose `handle_event(kind, vk)` and `toggle_pause()`. Accept injectable timer schedulers. Update `test_controller.py`.

## Resolution
- `DictationController` now owns modifier tracking, chord matching, busy/paused rules, and gesture state timing (`IDLE`, `PRESSING`, `WAIT`, `LOCKED`).
- Exposes single deep interface: `handle_event(kind, vk)` and `toggle_pause()`.
- Supports injected `schedule`, `cancel`, `now` for zero-delay deterministic testing.
- Comprehensive test coverage in `test_controller.py` (16 tests, passing in 0.001s).
