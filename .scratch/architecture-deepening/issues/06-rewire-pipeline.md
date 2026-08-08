# 06 — Rewire the app pipeline onto the session

**What to build:** the gesture callbacks become thin forwarders into the session module; the worker pipeline, `STATE`, and the `_LAST_*` side-channel globals disappear; the bubble, tray and log read session state instead of globals.

**Blocked by:** 04 — Migrate consumers onto the transcriber; 05 — Session module.

**Status:** ready-for-agent

- [ ] Hold-to-talk release and locked-mode stop both terminate through the same session `stop_and_paste` path, with today's behaviour preserved.
- [ ] A tap still discards (no bubble, no paste).
- [ ] Bubble, tray and log read session state, not module globals.
- [ ] No gesture callback reaches into `STATE` / `_LAST_*` globals any more.
