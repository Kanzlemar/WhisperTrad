# 05 — Session module

**What to build:** the record→paste pipeline as a module with a small interface — `start()` / `stop_and_paste()` / `discard()` — driven by injected adapters (recorder, transcriber, converter, clipboard/paste, notifier). The busy guard, the no-audio error and the conditional conversion live inside; the orchestration is proven with fake adapters.

**Blocked by:** 02 — Audio I/O module; 03 — Transcriber module.

**Status:** resolved

## Answer

Done. `session.py::Session` envelopes the record→convert→deliver choreography from `transcribe_and_configure`, with collaborators injected: a `Recorder`, a `Transcriber`, a converter/delivery function, transport-free policy callables (`recording_params`, `should_convert`, `delivery_mode`, `settings_getter`) and adapters (`run_in_background`, `notifier`). Its methods `start`/`stop_and_deliver`/`discard` carry the busy guard, no-audio → error bubble, non-Cantonese error, paste-newlines ordering, and build the done bubble with the transcript's `backend_label`. `test_session.py` pins exactly-once delivery + label, no-audio, empty-text, convert on/off and language-dependent convert policy, English non-conversion, transcribe-error bubbling + busy clear, type vs paste modes, fake delivery injection, and the busy preserve-noop.

## Comments

- [x] Exactly-once stop-delivery of one recording; behavior preserved
- [x] Busy-guard; half-recorded behavior defined and tested
- [x] no-audio/empty-text error paths tested
- [x] Session consumes the recorder/transcriber/config via seams; result label from the transcript
- [x] Uses its own recording-convert-deliver config; converter/delivery factored for tests; public API surface is minimal

- [x] `stop_and_paste` runs save → transcribe → (conditional convert) → clipboard → paste → done-bubble, exactly once, in that order.
- [x] No-audio yields an error bubble, not a paste.
- [x] The busy guard prevents overlapping sessions.
- [x] Adapters are injectable; tests assert exactly one paste and the correct attribution label with fakes.
- [x] Conversion applies only for zh/yue languages, matching today's rule.
