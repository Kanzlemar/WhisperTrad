# 01 — WhisperTrad Settings GUI (spec)

**What to build:** a Settings GUI opened from the app's tray that reads and writes a shared JSON config file next to the app, plus a settings module that the main app cold-reads instead of trusting hardcoded constants. Users can configure recording device, hotkey (capture-style), target language (auto or forced), Simplify→Traditional toggle, whisper model size, compute device (GPU/CPU), and the converter's Python path. Hotkey changes apply live (hook rebuild); device/sample/language/toggle apply next use; model/compute/python-path require a restart, which the app signals.

**Blocked by:** None — can start immediately.

**Status:** resolved

## Answer

Implemented on `main`, though the fluent GUI drops a piece of the original ask. A settings module (`settings.py`) owns load/save/validation with factory defaults and safe fallbacks (`test_settings.py` pins default/absent load, round-trip, invalid-value fallback); the main app cold-reads it at each recording/transcribe/hotkey decision point instead of module-level constants; a PySide6 + PyQt-Fluent-Widgets settings window (`settings_gui.py`) opens from the tray menu and writes the shared `settings.json`. Exposed controls: recording device, capture-style hotkey, language (auto/override), Simplify→Traditional toggle, model preset, compute device. Because the app cold-reads settings per event, hotkey and device/language changes apply live with no hook rebuild; restart-required model/compute changes surface via an in-window InfoBar (not a tray balloon). The converter's Python path selector that the original spec listed is **not** present in the Fluent GUI (the converter is inlined as a bundled tool). See commits `667b0ad` (Win11 Fluent GUI) and `77a38b1` (window reopen fix).

## Comments

- [x] Settings module: load/save/validation, factory defaults, safe fallback for absent/invalid values
- [x] Main app cold-reads the settings module at each decision point instead of module-level constants
- [x] Settings GUI bound to the shared file, opened from the tray
- [x] Controls present: recording device, capture-style hotkey, language (auto/override), trad toggle, model preset, compute device
- [x] Apply semantics: live via per-event cold-read; restart-required model/compute notify via in-window InfoBar
- [x] Converter Python-path control (dropped in the Fluent GUI)
- [x] First automated tests (stdlib unittest) on the settings-module seam, plus GUI smoke tests in `test_settings_gui.py`

Spec at `.scratch/settings-gui/spec.md`.

- [x] Add a settings module exposing load/save/validation with factory defaults mirroring today's hardcoded values; absent/invalid values fall back safely.
- [x] Refactor the main app to cold-read the settings module at each recording/transcribe/hotkey decision point instead of module-level constants.
- [x] Add a tray-menu entry that opens a PySide6 settings window bound to the shared settings file.
- [x] Expose: recording device picker, hotkey capture field, language (auto/override), Simplify→Traditional toggle, model size, compute device, converter Python path.
      — annotation: every field except the converter Python path ships; the
      converter was inlined as a bundled tool and the Fluent GUI deliberately
      drops that selector (see the Answer above).
- [x] Apply semantics: hotkey rebuilds the hook immediately; restart-required fields (model/compute/python) notify via tray/balloon; others cold-read next use.
      — annotation: superseded shape — per-event cold-read makes everything
      apply live/next-use; model/compute changes surface via an in-window
      InfoBar instead of a tray balloon.
- [x] Introduce the first automated tests (stdlib unittest) focused on the settings module seam: default/absent load, round-trip, invalid-value fallback, behaviour-free dev model/routing decisions.