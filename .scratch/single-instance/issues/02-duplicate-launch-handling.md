# 02 — duplicate launch exits early + launcher stops killing

**What to build:** double-clicking twice now ends with one running app and a
visible confirmation from it. The app entry point checks the instance seam
first thing — before the settings store opens and before any transcriber or
warmup work — and on duplication signals the live instance and exits silently.
The live instance pops a short "已經喺度行緊" bubble. The launcher's
kill-everything step is removed: starting the app becomes just "start it".

**Blocked by:** 01 (instance seam)

**Status:** resolved

- [x] With the mutex already held, the entry point exits before constructing
      the transcriber or opening the config store (patched-main harness)
- [x] The live instance's callback shows the already-running bubble through
      the existing notify seam
- [x] A free environment acquires and boots normally end-to-end
- [x] The launcher no longer kills any process
- [ ] Manual check: two rapid launches leave one instance plus one
      confirmation bubble — still owed; needs a real desktop session (the
      kernel-object behaviour behind it is covered by DuplicateLaunchTest,
      but this acceptance item is a manual observation and has not been
      performed yet)

## Comments

- Guard sits in `main()` right after DPI setup, before `config_store.start()`
  and the Transcriber; on duplication it pings and returns (exit 0). The
  winner registers the ping callback → `notify("已經喺度行緊 · WhisperTrad")`.
- Launcher (`start-whispertrad.bat`) is now just a Python-presence check +
  windowed start; the tray 退出 item is the shutdown path.
- Tests: `DuplicateLaunchTest` (patched-main harness — duplicate exits before
  store/transcriber sentinels; free env boots + ping reaches notify);
  `StartupOrderTest` now stubs the seam so tests never touch real kernel
  mutexes.
- Manual two-launch check still to be done by hand on a desktop session
  (kernel objects are exercised by the automated suite).
