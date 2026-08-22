# 01 — start_at_login setting + idempotent autostart apply

**What to build:** the 開機自啟動 intent becomes a real, persisted value: a new boolean setting (default off) added alongside the existing sections, with defaults and validation, so settings.json is the single source of truth for start-at-login. The autostart seam gains a symmetric set side driven by that flag — applying the Run key when true and removing it when false — that is idempotent in both directions (already-installed stays installed, already-absent stays absent) and surfaces registry failures instead of swallowing them. Its read side stays as today.

**Blocked by:** None — can start immediately.

**Status:** resolved

## Answer

Implemented. `settings` gained `general.start_at_login` (bool, default `false`) in defaults, with validation on load (non-bool falls back to `false`) and a `start_at_login(cfg)` cold-read helper — covered by `test_settings.py` (defaults, round-trip, invalid-input fallback). The autostart seam gained a symmetric reconcile, `apply_intent(enabled)`: it asks the Run key for its current state and only touches it when the state differs — returning `"enabled"` / `"disabled"` / `"noop"` — and it propagates real registry failures (permission etc.) to the caller instead of swallowing them; a genuinely-absent key when disabling is a silent noop. `is_enabled()` is unchanged. `test_autostart.ApplyIntentTest` pins both idempotence directions (install-when-absent, noop-when-present, remove-when-present, noop-when-absent, differing-command rewrites) and the set/delete failure propagation.

## Comments

- [x] New boolean setting with default `false` in defaults and validation, persisted on save, loadable by the cold read
- [x] Applying the flag installs the Run key when absent and leaves it alone when present; clearing removes it when present and leaves it alone when absent
- [x] Registry errors propagate to the caller (surfaced in the GUI debug log / save error) rather than crash or silently succeed
- [x] `apply_intent` tests cover both idempotence directions with the fake registry; existing tests stay green

- [x] New boolean setting with default `false` in defaults and validation, persisted on save, loadable by the cold read
- [x] Applying the flag installs the Run key when absent and leaves it alone when present; clearing removes it when present and leaves it alone when absent
- [x] Registry errors surface (debug log) rather than crash or silently succeed
- [x] Autostart seam tests cover both idempotence directions with the fake registry; existing tests stay green