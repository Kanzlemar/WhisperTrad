# Spec — 開機自啟動 switch wiring (autostart switch)

Status: ready-for-agent

## Problem Statement

The 開機自啟動 switch on the settings GUI's 一般 page is a one-way snapshot: it is
`setChecked()` once at page construction and `save()` never reads it. Toggling the
switch silently does nothing — the HKCU Run key is never touched, and the user is
not told. The autostart seam itself is well-formed and tested (fake registry), but
the GUI never drives it. The bug is invisible to the test suite because nothing
pins the `save()` path.

## Solution

The switch becomes real: `save()` reads it, persists the intent in settings.json,
and applies/unapplies the HKCU Run key through the existing autostart seam. The
settings file is the single source of truth; boot behaviour reads the same flag.

## User Stories

1. As a user, I want toggling 開機自啟動 in the settings GUI to register the app
   in Windows startup (HKCU Run key), so that my machine opens WhisperTrad at
   logon when I ask for it.
2. As a user, I want unchecking the switch to remove the Run key, so that I can
   cleanly opt out without editing the registry.
3. As a user, I want my choice to survive closing and reopening the settings
   window, so that the switch shows what is actually configured.
4. As a user, I want the switch's initial state to reflect the current registry
   state, so that the GUI never lies about start-at-login.
5. As a user, I want a registry failure (e.g. permission denied) to surface in
   the debug log rather than crash the settings window, so that I can diagnose
   why the app doesn't auto-start.
6. As a developer, I want the apply-on-save call to be idempotent, so that
   saving other settings never flips start-at-login unexpectedly.

## Implementation Decisions

- **New setting key** `general.start_at_login` (bool, default `false`), added to
  the settings module's defaults and validation, alongside the existing
  `recording` / `hotkey` / `language` / `model` / `ui` sections.
- **The `save()` interface of the settings GUI is the seam**: it already collects
  every page's value into the cfg dict; the 一般 page's switch is added to that
  collection like every other value. No new GUI-surface logic beyond the read.
- **Apply happens on save**: after persisting, if `start_at_login` is true and
  the Run key is not present, install it; if false and present, remove it. The
  autostart module (which already owns the winreg machinery and the frozen-build
  command string) gains a symmetric `set_enabled(bool)` interface; `is_enabled()`
  stays the read side.
- **Boot**: the main app's cold-read settings already load the file; the flag is
  informational at boot (the Run key does the work). The GUI re-reads
  `is_enabled()` when the window opens.
- Settings.json remains the single source of truth (ADR-0002 convention); the
  registry is treated as the applied state of that intent.

## Testing Decisions

- What makes a good test: assert the save path end-to-end through the GUI's
  `save()` with a fake registry and a temp settings file — external behaviour
  only, no real winreg writes, no GUI event loop beyond construction.
- Modules under test: the settings GUI's `save()` (switch → persisted flag →
  applied registry state), and the autostart module's new `set_enabled` with
  both "already in desired state" idempotence cases.
- Prior art: `test_autostart.py` (stdlib unittest + fake registry), and
  `test_settings.py` (tempdir + injected file path). The GUI-save test follows
  the existing smoke-test style in `test_settings_gui.py`.

## Out of Scope

- Changing where the Run key lives or how the frozen build is launched at logon.
- Any other 一般-page behaviour.
- The atomic-write fix for `save_settings` (separate spec) — this spec is
  independent and safe to land either side of it.

## Further Notes

- Identified in the 2026-08-15 architecture review (candidate 1): the switch was
  created and never connected; the deletion test on the dead switch moved
  nothing — the autostart module earns its keep, the GUI connection was missing.
- `test_settings_gui.py` covers the window and the mic/model widgets but never
  calls `save()` — this spec's tests are the first to pin it.
