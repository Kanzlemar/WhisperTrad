# Issue 03 — Migrate and Expand Bubble Tests

Status: resolved

Move `BubbleDpiTests` and `BubbleConcurrencyTest` from `test_whispertrad.py` into a focused `test_bubble.py`. Add tests covering `bubble_position` and lifecycle (`set_mode` / `hide`), and add `BubbleReexportTest` in `test_whispertrad.py`.

## Resolution
- Created `test_bubble.py` with 8 test cases:
  - `BubbleDpiTests`: DPI scaling, stable across settings open, glyph opacity, per-monitor V2 awareness.
  - `BubblePositionTest`: screen bottom-center placement calculation.
  - `BubbleLifecycleTest`: canvas sizes per mode (icon squares vs text pills), `set_mode` and `hide`.
  - `BubbleConcurrencyTest`: rapid concurrent mode switching without snapshot race conditions.
- Updated `test_whispertrad.py` with `BubbleReexportTest`, keeping `whispertrad.py` integration tests fast and focused.
- All 403 test cases in the test suite pass cleanly.
