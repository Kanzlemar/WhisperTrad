# 01 — Hotkey gesture detector (prefactor)

**What to build:** replace the current "keydown with matching modifiers → toggle recording" behaviour in the keyboard hook with a pure gesture detector. The detector receives raw hotkey down/up events (along with modifier state) and emits higher-level gestures: `long-press`, `tap`, `double-tap`. Until ticket 02 lands, the app keeps the existing single-press toggle behaviour exactly as today — this is a structural prefactor, not a behaviour change.

**Blocked by:** None — can start immediately.

**Status:** resolved

## Answer

Implemented on `main` as the pure `GestureDetector` in `gestures.py` — Win32-free, timing driven by an injected clock (`now` + `schedule`/`cancel` callbacks) so tests never sleep. `hook_proc` in `whispertrad.py` feeds keydown/keyup into the detector instead of calling the toggle directly. It classifies tap (<300ms, no side-effect), hold (>=300ms, fires `on_hold` on the way down and `on_release`), double-tap (two taps < 450ms gap → `on_double_tap`), and locked-stop. `test_gestures.py` pins the 300ms/450ms boundaries with a fake clock.

## Comments

- [x] Pure, Win32-free gesture detector (no ctypes, no hook) with injected clock
- [x] `hook_proc` feeds down/up into the detector instead of toggling directly
- [x] Behaviour identical to today for a short single press (toggle start/stop)
- [x] stdlib `unittest` tests pin tap/hold boundary at 300ms, double-tap window at 450ms, and stray single tap no-ops

- [x] Extract a pure, Win32-free gesture detector (no ctypes, no hook) that takes hotkey down/up events and classifies them: tap (<300ms press), long-press (>=300ms press), double-tap (two taps, gap <450ms).
- [x] Refactor `hook_proc` to feed keydown/keyup events into the detector, instead of calling `on_hotkey()` directly on every hotkey down.
- [x] Keep observable behaviour identical to today (short single press = toggle start/stop) so the app stays usable while the state machine lands.
- [x] Add stdlib `unittest` tests (matching test_settings.py style) for the detector: tap vs long-press boundary at 300ms, double-tap window at 450ms, stray single tap with no second press does nothing, double-tap interaction with press timing.