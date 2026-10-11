# Issue 02 — Rewire whispertrad.py

Status: resolved

Rewire `whispertrad.py` to instantiate `DictationController` directly without `GestureDetector` or callback lambdas.

## Resolution
- Removed `from gestures import GestureDetector`.
- Removed `_gesture` global and timer wrappers (`_timer_schedule`, `_timer_cancel`).
- `DictationController` now instantiated directly in `main()` with `session`, `settings_getter`, `notify`, `bubble`, `log`.
- All tests in `test_whispertrad.py` and `test_controller.py` pass.
