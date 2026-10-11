# Spec — Extract Floating Status Bubble into Deep Module `bubble.py`

Status: in-progress

## Problem Statement

The Win32 Layered Window floating status bubble is currently embedded directly inside `whispertrad.py` (lines 246 to 780, ~540 lines). This causes significant architectural friction:
1. `whispertrad.py` is the application composition root, tray orchestrator, and entry point, but more than half of its code consists of low-level Win32 GDI rasterization, Signed Distance Field (SDF) geometry math, anti-aliased font rendering, and per-pixel alpha DIB section manipulation.
2. Win32 ctypes structures and function prototypes (`BITMAPINFO`, `BLENDFUNCTION`, `CreateDIBSection`, `CreateCompatibleDC`, `SelectObject`, `UpdateLayeredWindow`, `DrawTextW`, etc.) pollute `whispertrad.py`'s global namespace even though only the Bubble uses them.
3. The Bubble's unit tests (`BubbleDpiTests`, `BubbleConcurrencyTest`) are trapped inside `test_whispertrad.py`, inflating `test_whispertrad.py` with GDI/window tests rather than application lifecycle/tray/main tests.

## Solution

1. **Extract `bubble.py`**:
   - Create `bubble.py` as a self-contained deep module encapsulating Win32 Layered Window creation, GDI DIB rasterization, SDF math, and 30fps animation loop behind a simple 4-method interface:
     - `Bubble(font_size=11, log=None)`
     - `set_mode(mode, text="", hold_s=0)`
     - `hide()`
     - `destroy()`
   - Also export helper `bubble_position(w, h)` for screen-centering.
2. **Rewire `whispertrad.py`**:
   - Import `from bubble import Bubble, bubble_position`.
   - Remove the ~540 lines of embedded GDI rendering and unused ctypes definitions from `whispertrad.py`.
   - Re-export `Bubble` and `_bubble_position` in `whispertrad.py` for backwards compatibility.
3. **Migrate and Expand Tests**:
   - Create `test_bubble.py` testing DPI scaling, alpha overlay, snapshot consistency, and concurrency.
   - Clean up `test_whispertrad.py` to focus on main/tray/startup lifecycle.
4. **Verification**:
   - All tests pass cleanly across virtualenv test runner.
