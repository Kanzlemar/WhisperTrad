# Spec — Session seam completed (session seam complete)

Status: ready-for-agent

## Problem Statement

The Session module's interface advertises an injectable settings source
(`settings_getter`), but the three policy decisions that matter most — which
recording device/sample rate, whether to convert to Traditional, and which
delivery mode (paste vs per-char typing) — bypass it through a hard module
import. The injection contract lies half the time: `test_session.py` asserts
conversion and delivery-mode policy through fakes that never replace the real
settings module, so those tests exercise the real module's behaviour, not the
orchestration under test.

## Solution

Finish the seam: every settings decision the Session makes arrives through the
constructor. The module import disappears from Session, and tests inject fakes
for all of it. The orchestration (busy guard, no-audio, conditional convert,
one delivery, done/error bubble) then tests through the same seam its callers
cross.

## User Stories

1. As a developer, I want every settings policy the Session applies to arrive
   as an injected dependency, so that the module's interface matches its
   implementation and tests inject what they assert.
2. As a developer, I want to replace the settings source in a test (e.g. an
   in-memory cfg) without monkeypatching the settings module, so that the
   orchestration tests are honest.
3. As a developer, I want the recording-device decision, the convert decision
   and the delivery-mode decision each injectable, so that each is asserted in
   isolation through fakes.
4. As a developer, I want the main app's wiring unchanged in shape — it already
   builds the Session with adapters — so that the deepening is a constructor
   change plus call-site updates, not a rewiring.
5. As a user, I want dictation behaviour unchanged, so that the seam completion
   introduces no behavioural surprise.

## Implementation Decisions

- **All policy callables become constructor parameters** of Session:
  `recording_params(cfg)`, `should_convert(cfg, lang)`, `delivery_mode(cfg)` —
  matching the existing pattern where recorder, transcriber, converter,
  deliver, and notifier already arrive as injected adapters. The module import
  of the settings module is removed.
- **Two options, one chosen shape**: (a) pass the settings module object and
  call its functions through it, or (b) pass the three callables. The chosen
  shape is (b) — callables — because it matches how every other dependency of
  Session is injected, keeps the cfg cold-read function (`settings_getter`)
  unchanged, and makes each policy fake trivially explicit at the call site.
- The cold-read function stays: the Session still asks for a fresh cfg per
  start/stop, preserving the app's no-shared-state convention.
- `test_session.py` is rewritten so every policy assertion drives a fake; the
  orchestration tests that previously leaked through to the real settings
  module are replaced with explicit fakes.

## Testing Decisions

- What makes a good test: assert the orchestration — exactly one delivery, the
  done-bubble label, busy-guard swallow, no-audio error, conditional convert —
  through injected fakes for recorder, transcriber, converter, deliver,
  notifier and the three policy callables. No real settings file, no mic, no
  clipboard.
- Modules under test: Session (rewritten suite) and the main app's wiring
  (smoke: the constructor call still supplies all dependencies).
- Prior art: the existing `test_session.py` fake-adapters style and
  `test_gestures.py`'s injected-fake pattern are the model; the leak is the
  only thing removed.

## Out of Scope

- The atomic-write and cold-read conventions (separate spec) — unchanged.
- Changing what the policy functions decide, or the settings module's shape.
- The hotkey decision module (separate spec), though its actions drive the
  same Session methods.

## Further Notes

- Identified in the 2026-08-15 architecture review (candidate 5): the partial
  seam — the deletion test says Session earns its keep, but its interface was
  dishonest about where policy comes from.
