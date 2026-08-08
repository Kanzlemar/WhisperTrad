# 01 — Two-root frozen path seam

**What to build:** When the app is frozen, `settings.json`, `app.log`, and the `_tmp.wav` scratch file resolve next to the executable (folder root, writable by the user), while bundled models resolve under `_internal/model`. In dev, everything stays in the source directory as today.

**Blocked by:** None — can start immediately.

**Status:** done (impl on branch Portable)

- [ ] `paths.resolve_paths()` returns a separate writable user root (exe dir) for settings/log/wav vs. a bundled root (`_MEIPASS`) for models, branching on `sys.frozen`
- [ ] `test_paths.py` updated to pin both roots with a fake frozen layout
- [ ] Dev mode still resolves everything from the source directory