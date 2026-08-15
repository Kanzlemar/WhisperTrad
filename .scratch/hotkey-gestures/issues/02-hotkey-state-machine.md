# 02 — Hold-to-talk, double-click lock, and locked-mode bubble

**What to build:** replace the old single-press toggle with the new gesture state machine driven by ticket 01's detector, plus a distinct visual state for locked-mode recording.

Behaviour:
- **Hold-to-talk:** press the hotkey down → recording starts immediately (bubble appears only once the press passes the 300ms tap threshold, so a stray quick press doesn't flash a mic); release → full pipeline (transcribe → convert → paste).
- **Tap (<300ms):** does nothing — discard any partial audio, show nothing.
- **Double-tap (two taps within 450ms):** enters locked mode → recording continues indefinitely (no auto-stop on silence) until the hotkey is pressed again.
- **Locked mode:** pressing the hotkey down again stops immediately and runs the full pipeline. Bubble uses a distinct colour (e.g. amber) so the user can tell locked mode apart from plain hold-to-talk.
- **Busy guard retained:** during a processing pipeline a hotkey press is ignored with the existing "still processing" notice.

**Blocked by:** 01 — Hotkey gesture detector.

**Status:** resolved

## Answer

Implemented on `main`. `GestureDetector` runs the IDLE/PRESSING/WAIT/LOCKED state machine: hold-to-talk starts recording (bubble appears only past the 300ms threshold), release runs the full pipeline; a quick tap (<300ms) displays nothing and discards; a double-tap within 450ms enters locked mode with a violet bubble (`LOCKED_BODY`); any press while locked stops immediately and runs the full pipeline; presses during an in-progress pipeline are swallowed with the existing "still processing" notice (busy guard in `whispertrad.hook_proc`). `test_gestures.py` covers the transition matrix with a fake clock; `whispertrad.py` wires `on_double_tap` to `_enter_locked` and `on_locked_stop` to `stop_and_deliver`.

## Comments

- [x] Full pipeline runs on hold release, matching today's toggle-off behaviour
- [x] Long-press ≥300ms shows the recording bubble and records until release
- [x] Quick tap (<300ms) produces no bubble, no pipeline handoff, no side-effects
- [x] Double-tap within 450ms enters locked mode: recording continues, no auto-stop, violet bubble distinct from hold-to-talk
- [x] While locked, one press stops and runs the full pipeline back to idle
- [x] Presses during an in-progress pipeline are ignored with the existing notice
- [x] Detector tests from ticket 01 still pass; state-machine transitions tested with a fake clock

- [ ] Full pipeline (record → transcribe → convert → paste) runs on hold release, matching today's behaviour on toggle-off.
- [ ] Long-press threshold 300ms: holding past it shows the recording bubble and keeps recording until release.
- [ ] A quick tap (<300ms) produces no bubble, no recording handoff into the pipeline, and no gesture side-effects.
- [ ] Double-tap (both taps quick, within 450ms) enters locked mode: recording continues past releases, no auto-stop, and the bubble is clearly distinguishable from hold-to-talk.
- [ ] While locked, one hotkey button press stops and runs the full pipeline, returning to idle.
- [ ] Presses during an in-progress pipeline are ignored (existing "still processing" notice preserved).
- [ ] Detector tests from ticket 01 still pass; add the state-machine transition tests (using fake clock/detector if needed) in the same unittest style.