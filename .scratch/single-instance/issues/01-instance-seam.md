# 01 — instance seam：named mutex + alive event

**What to build:** a small injectable module that can answer "am I the first
WhisperTrad on this machine right now?" and let a later process ping the
running one. Acquire returns ownership-or-not against a named mutex; signal
sets a named event; registering a callback runs it when that event fires.
Names are parameters, so tests never collide with a real running app or with
each other.

**Blocked by:** None — can start immediately.

**Status:** resolved

- [x] Acquiring in one "process" succeeds; a second acquire with the same
      names reports already-running and does not take ownership
- [x] The second party's signal fires the first owner's registered callback
- [x] Releasing/abandoning (simulating death) lets a fresh acquire succeed —
      no stale lock
- [x] All operations work with unique injected names per test run and no real
      desktop interaction

## Comments

- Implemented as `instance.py` (`SingleInstance`), tests in `test_instance.py`
  (real kernel objects, `Global\WhisperTradTest.<uuid>.*` names per run).
  Mutex ownership is thread-scoped, so the duplicate contender runs on its
  own thread to stand in for a second process.
- The ping channel is a named **semaphore**, not an event: rapid pings on an
  auto-reset event coalesce (second SetEvent while signalled is a no-op), so
  one of two quick launches would never see its bubble. A semaphore counts
  every ping; each is consumed by exactly one callback.
