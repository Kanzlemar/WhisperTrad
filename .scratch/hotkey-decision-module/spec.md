# Spec — Hotkey decision module (hotkey decision module)

Status: ready-for-agent

## Problem Statement

The app's most valuable decision surface — "does a Ctrl+Win down/up sequence
record → transcribe → deliver, does the busy guard swallow the key, when does
the gesture get a press_up" — lives inside the Win32 hook callback
(`hook_proc`) with no test coverage. The decision logic is glued to the ctypes
callback: it reads the real settings file per keydown, mutates a module-global
modifier-state dict, and dispatches into the gesture. Every leaf beneath it
(hotkey matching, the gesture state machine, the session) is heavily tested;
the wiring between them — exactly where match-and-swallow bugs live — is not.
The current tests cover the bubble rendering and two trivial helpers, nothing
else in the main module.

## Solution

Extract a pure decision module: key event, modifier state, hotkey config and
busy flag in; action out (press_down / press_up / swallow / ignore). The hook
callback becomes a thin adapter that only decodes the ctypes event, cold-reads
the settings file (kept as today), and applies the action. The decision logic
becomes testable with synthetic key events, no Win32, no file, no globals.

## User Stories

1. As a developer, I want the match-and-swallow decision as a pure function of
   its inputs, so that I can test "Ctrl+Win down with non-default hotkey" as a
   unit test.
2. As a developer, I want the busy-guard swallow ("Still processing, please
   wait...") expressed by the decision module, so that the rule is pinned by
   tests and can't regress.
3. As a developer, I want the modifier-state tracking to be an input/output of
   the decision module rather than a module global, so that tests drive it
   without monkeypatching.
4. As a developer, I want the press_up asymmetry — a base-key release fires
   press_up even when the full chord isn't held — pinned by a test, so that the
   current behaviour is deliberate and visible.
5. As a developer, I want the hook callback to be a thin adapter with no
   decision logic, so that Win32 decoding and policy rules can't tangle.
6. As a user, I want every hotkey behaviour (tap, hold-to-talk, double-tap
   lock, busy swallow, paused mute) to behave exactly as today, so that this
   refactor changes no feel.

## Implementation Decisions

- **A pure decision module**: a small module whose public surface takes
  (key event kind, vk code, modifier state, hotkey config, busy flag, paused
  flag) and returns one of the actions `press_down` / `press_up` / `swallow` /
  `ignore`, plus the updated modifier state. All matching rules currently
  inside the callback move behind it, including the busy guard and the
  hotkey-match gating.
- **The hook callback becomes the thin adapter**: it decodes the
  `KBDLLHOOKSTRUCT`, cold-reads the settings file via the existing
  `current_settings`, feeds the decision module, and applies the action
  (dispatch to gesture/session, swallow, or fall through). No rules live in
  the adapter.
- **Current behaviour is the contract**: including the asymmetric press_up
  rule (up fires when `vk == hotkey.vk` regardless of modifiers) and the
  busy-swallow notification — the decision module reproduces them exactly;
  any intended change becomes a separate decision.
- The global modifier-state dict is replaced by state passed into and returned
  from the decision module; the adapter owns the storage between events.
- The cold-read of settings stays in the adapter for now — it becomes safe as
  a consequence of the atomic-write spec; caching is a separate concern.

## Testing Decisions

- What makes a good test: synthetic key events — down/up sequences with
  configured and default hotkeys, busy and idle, paused and unpaused, full
  chord vs bare base-key release — asserting exactly the action sequence
  produced, no Win32, no file, no gestures.
- Modules under test: the decision module (new, exhaustive suite) and the
  adapter wiring (smoke tests with fakes for the gesture and settings read).
- Prior art: `test_gestures.py` (pure state-machine assertions with injected
  clock/scheduler) and `test_settings.py` (injected cfg) are the models.

## Out of Scope

- Changing hotkey semantics, gesture timing or the pause behaviour.
- Caching the per-keydown settings read (performance; the atomic-write spec
  handles correctness).
- The Win32 hook installation itself, the tray, or the session orchestration
  (separate specs).

## Further Notes

- Identified in the 2026-08-15 architecture review (candidate 7): the review's
  strongest testability finding — the app's core decision wiring is untestable
  while every leaf beneath it is exemplary. It pairs with the atomic-write
  spec, which makes the adapter's cold read safe to keep.
