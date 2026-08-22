# 01 — Session's three policy decisions injected

**What to build:** the Session module's interface stops lying. All three settings policies it applies — which recording device/sample rate, whether to convert to Traditional, and which delivery mode (paste vs per-char typing) — arrive as constructor-injected callables, matching how its recorder, transcriber, converter, deliver and notifier adapters already arrive. The hard module import disappears, and the cold-read settings source stays exactly as today. The suite is rewritten so every policy assertion drives an explicit fake, and the orchestration tests that previously leaked through to the real settings module become honest. The main app's wiring keeps its current shape — a constructor change plus call-site updates — and dictation behaviour is unchanged.

**Blocked by:** None — can start immediately.

**Status:** resolved

## Answer

Implemented: `Session.__init__` now takes `recording_params`, `should_convert` and `delivery_mode` as injected policy callables (session.py); the `import settings` inside session.py is gone. `whispertrad.main()` passes the real settings-module functions at the call site. `test_session.py` was rewritten: a `FakePolicy` wrapper records every call, the three policies are explicit fakes in every test (device/rate passthrough, convert-on/off, delivery-mode type/paste, plus "policy sees (cfg, language)" assertions), and no test path reaches the real settings module. 17 tests green; `test_whispertrad.py` (app wiring smoke) stays green.

## Comments

- [x] Three policy decisions injected as callables into the Session constructor; settings module import removed from Session
- [x] Cold-read settings source unchanged; main app wiring updated in shape, not rewired
- [x] Orchestration asserted through fakes for all adapters and all three policies: exactly one delivery, done-bubble label, busy-guard swallow, no-audio error, conditional convert
- [x] No test leaks through to the real settings module; no real mic, file or clipboard in the suite

- [x] Three policy decisions injected as callables into the Session constructor; settings module import removed from Session
- [x] Cold-read settings source unchanged; main app wiring updated in shape, not rewired
- [x] Orchestration asserted through fakes for all adapters and all three policies: exactly one delivery, done-bubble label, busy-guard swallow, no-audio error, conditional convert
- [x] No test leaks through to the real settings module; no real mic, file or clipboard in the suite