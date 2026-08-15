# 01 — Single-lock state machine + snapshot rendering

**What to build:** the bubble's state machine stops racing. Every mutable field the painter reads — mode, text, phase, shake and the canvas dimensions — is guarded by one lock, and the anim loop renders from a consistent snapshot taken under that lock, so a cached static layer can never be indexed with dimensions from a different mode transition. Rapid mode changes (tap → hold → error, text pill → recording square) never stall or freeze the bubble. The public interface (`set_mode`, `hide`, `destroy`) and every visual detail stay exactly as today; only internals and a new concurrency test change.

**Blocked by:** None — can start immediately.

**Status:** resolved

## Answer

Implemented in `whispertrad.py::Bubble`. Every mutable field the painter reads — mode, text, phase, shake and the canvas dims (plus the window offset) — is now written and snapshot-read under the single `_anim_lock`. `_render` / `_static` / `_overlay_text` take explicit dimensions; a `_BubbleSnap` namedtuple captures the whole painter state under the lock, and the anim loop renders from it after re-checking the stop event (and a superseded-loop token) so at most one thread animates a frame and a cached static layer can never be indexed with another transition's dims. Public `set_mode` / `hide` / `destroy` are unchanged. `BubbleConcurrencyTest` runs three `set_mode` threads against a stub paint sink (`SetWindowPos`/`ShowWindow` no-op'd — a cross-thread placement call on the pump-less test thread blocks ~30 s) and asserts every observed (mode, dims) render belongs to one transition with no exception surfacing. The anim-token bump retires superseded anim loops even though each `set_mode` re-clears the shared stop event (the pre-fix behaviour of one clear racing many loops is gone).

## Comments

- [x] Canvas dimensions move under the same lock as the rest of the state the painter reads
- [x] Anim loop renders from a consistent snapshot; at most one thread paints at a time
- [x] Concurrent `set_mode` threads + paint loop: no exception surfaces from the render path and every observed (mode, dims) pair belongs to a single mode transition
- [x] Existing render/overlay tests stay green with the interface unchanged

- [ ] Canvas dimensions move under the same lock as the rest of the state the painter reads
- [ ] Anim loop renders from a consistent snapshot; at most one thread paints at a time
- [ ] Concurrent `set_mode` threads + paint loop: no exception surfaces from the render path and every observed (mode, dims) pair belongs to a single mode transition
- [ ] Existing render/overlay tests stay green with the interface unchanged