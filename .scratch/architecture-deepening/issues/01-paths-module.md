# 01 — Paths module (prefactor)

**What to build:** a single small module that owns every runtime path the app resolves — settings file, wav scratch, log, models dir — with one `frozen` flag switching to the packaged `_internal` layout. No module computes its own path any more; each asks this module.

**Blocked by:** None — can start immediately.

**Status:** ready-for-agent

- [ ] Every runtime path (settings, wav scratch, log, models dir) resolves through one paths helper.
- [ ] A `frozen` flag points all paths into the packaged layout; clear points to the source-dir layout.
- [ ] Unit tests cover both layouts with a fake directory, no runtime deps.
- [ ] No module resolves its own path independently any more.
