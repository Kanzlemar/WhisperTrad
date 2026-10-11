# Issue 01 — Extract Bubble Class and GDI Rasterizer into bubble.py

Status: resolved

Create `bubble.py` encapsulating all Win32 GDI, Layered Window, SDF math, and animation loop logic behind `Bubble` and `bubble_position`.

## Resolution
- Created `bubble.py` as a standalone deep module.
- Encapsulated Win32 GDI, DIB sections, SDF rasterization, anti-aliased font rendering, and per-pixel alpha layered window management.
- Provided public interface: `Bubble(font_size=11, log=None)`, `set_mode`, `hide`, `destroy`, and helper `bubble_position(w, h)`.
