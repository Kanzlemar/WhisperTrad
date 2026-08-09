# ADR-0001 — Scale down the floating status bubble

- Status: Accepted
- Date: 2026-08-09

## Context

The floating status bubble (`Bubble`, `whispertrad.py:312`) renders a Wispr-Flow
style rounded mic pill at the bottom-center of the primary screen. The user finds
the current size too big and wants it "a bit smaller" across every state
(recording / processing / locked / error / done / text).

## Decision

Shrink the whole bubble proportionally by a factor of **0.72**, applied to every
geometry constant of the `Bubble` class. Values are rounded to sensible integers:

| Constant      | Before | After | Note                       |
|---------------|--------|-------|----------------------------|
| `BODY`        | 48     | 35    | icon-box side length       |
| `ICON`        | 26     | 19    | icon draw size, px         |
| `R`           | 22     | 16    | corner radius, px          |
| `SHADOW`      | 9      | 6     | drop-shadow padding, px    |
| `PAD_X`       | 16     | 12    | horizontal pill padding    |
| `PAD_Y`       | 8      | 6     | vertical pill padding      |
| `ICON_GAP`    | 9      | 6     | gap between icon and label |
| `font_size`   | 13     | 11    | floor, see below           |
| pulse halo    | 2.0 + 6.0 p | 1.4 + 4.3 p | `ring_off` in `_render` |

Recording-state canvas goes from 66 × 66 px to 47 × 47 px.

### Font floor

The done/text pills print CJK+Latin labels (e.g. `已貼入 · faster-whisper …`).
A strict 0.72 scaling would produce ~9–10 px Chinese glyphs, which are not
readable. The font therefore has a **floor of 11 px** even though the rest of the
geometry scales strictly. The icon state and the shape of the pills still follow
0.72.

### Animation halo

`ring_off` in `_render` is expressed in absolute pixels (`2.0 + 6.0*pulse`). With
a smaller body it would visually blow up relative to the bubble, so it scales
along at the same factor. The error-shake amplitude and AA radii stay unchanged
(fine at this size).

## Consequences

- Everything derives from `Bubble` class constants (`_canvas_size`, `_static`,
  `_render`, `_paint`); no other module reads the bubble's size, so the shrink
  is contained in `whispertrad.py`.
- The process is not DPI-aware; on HiDPI displays Windows bitmap-scales the
  layered window, so the bubble still shrinks visually as expected.
- `notify()` text pills use the same font and also drop to 11 px.