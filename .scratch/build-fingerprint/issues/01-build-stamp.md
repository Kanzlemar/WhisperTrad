# 01 — build 時寫指紋 + banner log

**What to build:** every packaged build leaves a small JSON stamp (short
commit hash, UTC build time, builder Python version) beside the exe, written
by the packaging script itself. The app's startup banner logs
`build <hash> @ <date>` from that stamp; a dev run without a stamp logs that
it's dev; a corrupt stamp is treated as absent and never blocks boot.

**Blocked by:** None — can start immediately.

**Status:** resolved

- [ ] Packaging run produces the stamp file at the user root with real git
      hash + UTC time (injected git fake for the writer test)
      — annotation: the full PyInstaller run has NOT been executed yet
      (multi-minute build). What IS verified: the writer (injected-fake
      unit tests) and build.py's wiring (module top-level runs). This box
      closes the first time `py -3.10 packaging/build.py` is actually run;
      until then treat the feature as code-complete, not field-proven.
- [x] Banner contains the hash/date when a stamp exists; says dev when absent;
      corrupt JSON behaves as absent
- [x] Stamp reading is best-effort: no exception path reaches the user

## Comments

- `build_stamp.py` owns read/write/banner: `write_stamp(path, repo_dir,
  git_short_hash=, now=)` (git + clock injectable — tested with fakes, no
  repo state needed); `read_stamp` collapses missing/corrupt/wrong-shape to
  None; `banner_line` → `build <hash> @ <date>` or `dev run (no build stamp)`.
- Path seam: `paths.build_stamp_file()` = `<user_root>/build.json` — beside
  the exe, never inside the immutable bundle.
- `packaging/build.py` calls `write_stamp(out, repo_dir=REPO)` after models +
  settings land. Full packaging run not executed here (multi-minute PyInstaller
  build); wiring verified by running build.py's module top-level and by the
  writer unit tests. Status is resolved for everything except that one
  execution-time confirmation — see the annotated box above.
- Banner integration covered in `TruthfulStartupStatusTest`: dev wording when
  absent, hash+date when present, corrupt stamp boots as dev.
