# 06 — Rewire the app pipeline onto the session

**What to build:** the gesture callbacks become thin forwarders into the session module; the worker pipeline, `STATE`, and the `_LAST_*` side-channel globals disappear; the bubble, tray and log read session state instead of globals.

**Blocked by:** 04 — Migrate consumers onto the transcriber; 05 — Session module.

**Status:** resolved

## Answer

Done. The gesture callbacks are thin forwarders into the session: `on_press` → `_session.start()`, `on_release_stop` → `_session.stop_and_deliver()`, `on_tap_alone` → `_session.discard()`, `on_locked_stop` → `_session.stop_and_deliver()` — both hold-release and locked-mode stop share the same path. Tap discards silently (no conversion, no delivery). Tray/busy read session state (`_session.recording`, `_session.busy`); the bubble and log arrive through session adapters. A repo-wide grep confirms no `STATE`/`_LAST_*` globals remain anywhere.

## Comments

- [x] Only `Session` mutates its own state; no gesture callback reaches into module globals
- [x] Hold-and-let-go stops the same way locked-mode stop does (single canonical path), same bubbles
- [x] Bubble, tray and log read session state, not module globals
- [x] No `STATE`/`_LAST_*` global remains
- [x] Main-region functions exist only to wire the seams into keyboard hooks

- [x] Hold-to-talk release and locked-mode stop both terminate through the same session `stop_and_paste` path, with today's behaviour preserved.
- [x] A tap still discards (no bubble, no paste).
- [x] Bubble, tray and log read session state, not module globals.
- [x] No gesture callback reaches into `STATE` / `_LAST_*` globals any more.
