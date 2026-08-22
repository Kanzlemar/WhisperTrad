# 01 — Atomic settings save with concurrency test

**What to build:** saving settings while the hotkey hook cold-reads the file can no longer hand a partial file to any reader. `save_settings` writes the new configuration to a temp file in the same directory, flushes and fsyncs, then atomically replaces the target — so any reader sees either the complete old config or the complete new config, never a truncated one. A crash (or failure) between write and replace leaves the old settings.json intact. The public interfaces of `save_settings` and `load_settings` do not change, so no caller or existing test moves. The per-keydown cold-read convention stays as designed; nothing gets lock or shared state.

**Blocked by:** None — can start immediately.

**Status:** resolved

## Answer

Implemented. `save_settings` now writes via `tempfile.mkstemp` in the same directory, flushes + `os.fsync`, then `os.replace` (with a short `PermissionError` retry — Windows renames over an open file transiently violating sharing). Temp file is unlinked on failure. `load_settings` gained a brief retry on transient `OSError`/`ValueError` (mid-replace reads on Windows raise `PermissionError`) so a hotkey keystroke landing in the rename window never runs on defaults; a genuinely absent file still resolves to defaults immediately. Both public signatures unchanged. New `AtomicSaveTest` in test_settings.py: writer-loop + reader-loop concurrency (no partial/mixed/default reads observed, 20/20 repeated runs), crash-between-write-and-replace leaves the old file byte-identical + no leftover temp files, and no-temp-leftovers after repeated saves. 57 settings tests green.

## Comments

- [x] `save_settings` writes via same-directory temp file + atomic replace (flush/fsync before replace, temp clean-up on failure)
- [x] Concurrent writer loop + reader loop over a temp settings file never raises from a partial JSON and always observes either the old or the new complete configuration
- [x] Crash-after-write simulation leaves the previous settings file fully intact
- [x] Existing sequential settings tests stay green with no interface changes

- [x] `save_settings` writes via same-directory temp file + atomic replace (flush/fsync before replace, temp clean-up on failure)
- [x] Concurrent writer loop + reader loop over a temp settings file never raises from a partial JSON and always observes either the old or the new complete configuration
- [x] Crash-after-write simulation leaves the previous settings file fully intact
- [x] Existing sequential settings tests stay green with no interface changes