# 01 — Paths module (prefactor)

**What to build:** a single small module that owns every runtime path the app resolves — settings file, wav scratch, log, models dir — with one `frozen` flag switching to the packaged `_internal` layout. No module computes its own path any more; each asks this module.

**Blocked by:** None — can start immediately.

**Status:** resolved

## Answer

Done in `ca6b6cc`. `paths.py` exposes `resolve_paths(root_dir=None, frozen=None)` returning both roots plus every runtime path under them — `settings_file`, `wav_scratch`, `log_path`, `models_dir`, `user_models_dir`. The `frozen` flag points into the packaged layout (bundle root `sys._MEIPASS` for immutable `model/`, writable user root next to the exe); dev points both roots at the module dir. `test_paths.py` covers both layouts with a forced `root_dir`/`frozen` and no runtime deps. No runtime module resolves its own settings/wav/log/models path any more — `whispertrad`, `model_hub`, `transcriber` and `settings_gui` all ask `paths` (the remaining `__file__`-derived paths in `autostart`/`packaging`/standalone-GUI-default are launch/build concerns, not runtime data paths).

## Comments

- [x] Every runtime path (settings, wav scratch, log, models dir) resolves through one paths helper
- [x] A `frozen` flag points all paths into the packaged layout; dev points to the source-dir layout
- [x] Unit tests cover both layouts with a fake directory, no runtime deps
- [x] No module resolves its own runtime path independently any more

- [x] Every runtime path (settings, wav scratch, log, models dir) resolves through one paths helper.
- [x] A `frozen` flag points all paths into the packaged layout; clear points to the source-dir layout.
- [x] Unit tests cover both layouts with a fake directory, no runtime deps.
- [x] No module resolves its own path independently any more.
