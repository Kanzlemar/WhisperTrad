# Spec — Bubble state machine: thread-safe at the interface (bubble thread safety)

Status: ready-for-agent

## Problem Statement

The Bubble is the app's deepest module — a small two-method interface
(`set_mode` / `hide`) over ~480 lines of SDF rasterisation and layered-window
plumbing — but its state machine races. `set_mode` is called from the hook
thread and the session worker thread; it writes mode/text/phase under a lock
but the canvas dimensions outside it, while the anim thread reads all of it
lock-free every frame. A mode transition between two canvas sizes (text pill →
recording square) can hand the painter a cached static buffer built for the old
dimensions; the paint then indexes out of range, logs "bubble paint error" and
freezes the bubble until the next mode change. The pure render function is
tested; the racy caller pattern around it is not — and the last two bubble
fixes both landed in this untested area.

## Solution

Make the state machine single-locked and snapshot-based: all mutable state
(including canvas dimensions) is written and read under one lock, and the anim
thread renders from a consistent snapshot taken under that lock. The interface
stays exactly as-is; only the internals and a new concurrency test change.

## User Stories

1. As a user, I want the bubble to keep animating through rapid mode changes
   (tap → hold → error), so that it never freezes mid-dictation.
2. As a user, I want switching between a text pill and a recording square to
   never glitch or stall, so that a status transition during dictation is
   reliable.
3. As a developer, I want every state field read by the painter to be covered
   by the same lock that guards writes, so that no snapshot can straddle two
   mode transitions.
4. As a developer, I want the anim loop to render from a snapshot, so that the
   cached static layer and the canvas dimensions always agree.
5. As a developer, I want a concurrent set_mode test, so that the race is
   pinned and cannot regress.
6. As a developer, I want the public interface (`set_mode`, `hide`, `destroy`)
   unchanged, so that callers and their tests don't move.

## Implementation Decisions

- **One lock covers all mutable state**: the canvas dimensions move under
  `_anim_lock` alongside mode, text, phase and shake. The lock is the only
  writer protocol for state that the painter reads.
- **Snapshot rendering**: `_anim_loop` takes a consistent snapshot (mode, text,
  phase, shake, canvas dims) under the lock, then calls the renderer with the
  snapshot as parameters — the renderer becomes a pure function of its inputs
  and the cached static layer can never mismatch the dimensions it indexes.
- **Single anim thread**: a new `set_mode` must not overlap the previous anim
  loop's frame; the loop re-checks its stop event after snapshotting, before
  painting, so at most one thread paints at a time.
- No change to the Win32 window machinery, the SDF rasterisation, the cache
  key, or the state colours (ADR-0001 values stay).

## Testing Decisions

- What makes a good test: drive the state machine concurrently — threads
  calling `set_mode` with alternating text/icon modes while a paint loop
  renders — and assert no exception surfaces from the render path and that
  every observed (mode, dims) pair belongs to a single `set_mode` call.
- Modules under test: the Bubble's state machine. Where the real Win32 window
  is a barrier in CI, the test constructs the window as today's render tests
  do (the app is Windows-only; `test_whispertrad.py` already exercises render
  paths synchronously) and adds the concurrent variant with a stub paint sink.
- Prior art: `test_whispertrad.py`'s synchronous render/overlay tests; the
  concurrency test follows `test_session.py`'s threading style.

## Out of Scope

- The Qt migration of the Bubble (ADR-0003 defers it; this deepening stays in
  the Win32 GDI implementation and does not conflict).
- Any visual change: sizes (ADR-0001), colours, animations all stay as-is.
- The hook/gatherer side (separate spec) — only the Bubble's own state
  machine is in scope.

## Further Notes

- Identified in the 2026-08-15 architecture review (candidate 6): the classic
  shape of "pure function extracted for testability, bug in the caller" — the
  renderer is deterministic and tested, the state machine around it is racy
  and untested. Two recent bubble fixes (DPI sizing, opaque glyphs) both
  landed in exactly this area.
