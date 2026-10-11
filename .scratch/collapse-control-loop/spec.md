# Spec — Collapse Dictation Control Loop

Status: in-progress

## Problem Statement

The dictation control loop in WhisperTrad is currently fragmented across four modules:
1. `controller.py`: `DictationController` owns modifier state `_hotkey_state` and dispatching, but delegates matching rules to `hotkey_decision.py` and timing/gestures to `gestures.py`.
2. `hotkey_decision.py`: A 50-line shallow module containing a single pure function `decide(kind, vk, mods, hotkey_cfg, busy, paused)` returning `(action, updated_mods)`. Extracted solely for synthetic unit testing.
3. `gestures.py`: A 115-line state machine `GestureDetector` that tracks tap vs hold vs double-tap and locked mode, firing 6 callbacks.
4. `whispertrad.py`: The entrypoint constructs `GestureDetector` with 6 callback lambdas connecting it to `Session` and `DictationController.enter_locked()`, and constructs `DictationController` passing the gesture instance, creating an awkward circular dependency.

Understanding what happens upon a key event requires bouncing between all four files.

## Solution

Deepen `controller.py` into one deep module `DictationController`:
- Internalize hotkey decision rules (match, swallow on busy, paused mute, base-key release) using `hotkey_chord` directly.
- Internalize gesture state detection (tap, hold, double-tap, locked mode) and timer management.
- Expose a small, clean external interface to the Win32 hook adapter:
  - `handle_event(kind, vk) -> bool` (swallows when True)
  - `toggle_pause() -> bool`
  - `paused -> bool`
- Accept dependencies as injected adapters: `session`, `settings_getter`, `notify`, `bubble`, `log`, and optional timer schedulers (`schedule`, `cancel`, `now`) for deterministic zero-wait testing.
- Eliminate circular callback wiring in `whispertrad.py`.
- Delete shallow modules `hotkey_decision.py` and `gestures.py`.
- Consolidate test coverage into `test_controller.py`.

## User Stories

1. As a maintainer, I want the dictation control loop to concentrate in one module so that modifier tracking, key filtering, and gesture transitions have strong locality.
2. As a caller (Win32 hook adapter), I want a single interface method `handle_event(kind, vk)` that handles all dictation orchestration and returns a swallow decision.
3. As a developer, I want timer scheduling to be injectable so that tap/hold/double-tap sequences can be tested deterministically without real clock delays.

## Implementation Decisions

- `controller.py`: Absorb `decide` logic and `GestureDetector` state machine.
- `whispertrad.py`: Instantiate `DictationController` directly; eliminate `GestureDetector` and 6 callback lambdas.
- `hotkey_decision.py`: Delete file.
- `gestures.py`: Delete file.
- `docs/glossary.md`: Add "Dictation controller" and "Control loop" definitions.

## Testing Decisions

- `test_controller.py` becomes the single test surface for the control loop:
  - Chord matching and modifier tracking.
  - Busy-swallow notification.
  - Paused bypass.
  - Short tap discarding.
  - Hold-to-talk start and release-stop delivery.
  - Double-tap lock mode entering and unlocking.
- `test_hotkey_decision.py` and `test_gestures.py` are retired in favor of `test_controller.py`.
