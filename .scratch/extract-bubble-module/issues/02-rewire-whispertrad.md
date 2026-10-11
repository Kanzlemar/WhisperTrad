# Issue 02 — Rewire whispertrad.py to Use bubble.py

Status: resolved

Rewire `whispertrad.py` to import `Bubble` and `bubble_position` from `bubble.py`. Remove the ~540 lines of embedded GDI code and unneeded ctypes definitions, while maintaining `whispertrad.Bubble` re-export for compatibility.

## Resolution
- `whispertrad.py` imports `Bubble` and `bubble_position` from `bubble`.
- Removed embedded `class Bubble`, `_BubbleSnap`, math helpers, rasterizers, and GDI ctypes declarations from `whispertrad.py`.
- Re-exported `Bubble` and `_bubble_position` for backward compatibility with tests and callers.
- All 23 tests in `test_whispertrad.py` pass.
