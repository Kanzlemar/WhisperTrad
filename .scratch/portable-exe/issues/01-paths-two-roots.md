# 01 — Two-root frozen path seam

**What to build:** When the app is frozen, `settings.json`, `app.log`, and the `_tmp.wav` scratch file resolve next to the executable (folder root, writable by the user), while bundled models resolve under `_internal/model`. In dev, everything stays in the source directory as today.

**Blocked by:** None — can start immediately.

**Status:** resolved (verified on main)

## Answer

Implemented; `Portable` is a fully merged ancestor of `main` (branch is a leftover — nothing to merge). The seam lives in `paths.resolve_paths(root_dir, frozen)` and has since been re-captured by the architecture-deepening tracker (paths module ticket): a writable user root next to the exe for `settings.json`/`app.log`/`_tmp.wav`, a bundled `sys._MEIPASS` root for models, dev unchanged. `test_paths.py` pins both layouts with a forced root/frozen.

- [ ] `paths.resolve_paths()` returns a separate writable user root (exe dir) for settings/log/wav vs. a bundled root (`_MEIPASS`) for models, branching on `sys.frozen`
- [ ] `test_paths.py` updated to pin both roots with a fake frozen layout
- [ ] Dev mode still resolves everything from the source directory