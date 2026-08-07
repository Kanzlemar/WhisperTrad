# 01 — Hotkey gesture detector (prefactor)

**What to build:** replace the current "keydown with matching modifiers → toggle recording" behaviour in the keyboard hook with a pure gesture detector. The detector receives raw hotkey down/up events (along with modifier state) and emits higher-level gestures: `long-press`, `tap`, `double-tap`. Until ticket 02 lands, the app keeps the existing single-press toggle behaviour exactly as today — this is a structural prefactor, not a behaviour change.

**Blocked by:** None — can start immediately.

**Status:** ready-for-agent

- [ ] Extract a pure, Win32-free gesture detector (no ctypes, no hook) that takes hotkey down/up events and classifies them: tap (<300ms press), long-press (>=300ms press), double-tap (two taps, gap <450ms).
- [ ] Refactor `hook_proc` to feed keydown/keyup events into the detector, instead of calling `on_hotkey()` directly on every hotkey down.
- [ ] Keep observable behaviour identical to today (short single press = toggle start/stop) so the app stays usable while the state machine lands.
- [ ] Add stdlib `unittest` tests (matching test_settings.py style) for the detector: tap vs long-press boundary at 300ms, double-tap window at 450ms, stray single tap with no second press does nothing, double-tap interaction with press timing.