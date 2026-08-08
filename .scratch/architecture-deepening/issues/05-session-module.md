# 05 — Session module

**What to build:** the record→paste pipeline as a module with a small interface — `start()` / `stop_and_paste()` / `discard()` — driven by injected adapters (recorder, transcriber, converter, clipboard/paste, notifier). The busy guard, the no-audio error and the conditional conversion live inside; the orchestration is proven with fake adapters.

**Blocked by:** 02 — Audio I/O module; 03 — Transcriber module.

**Status:** ready-for-agent

- [ ] `stop_and_paste` runs save → transcribe → (conditional convert) → clipboard → paste → done-bubble, exactly once, in that order.
- [ ] No-audio yields an error bubble, not a paste.
- [ ] The busy guard prevents overlapping sessions.
- [ ] Adapters are injectable; tests assert exactly one paste and the correct attribution label with fakes.
- [ ] Conversion applies only for zh/yue languages, matching today's rule.
