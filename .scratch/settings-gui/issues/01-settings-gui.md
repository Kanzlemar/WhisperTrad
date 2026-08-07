# 01 — WhisperTrad Settings GUI (spec)

**What to build:** a Settings GUI opened from the app's tray that reads and writes a shared JSON config file next to the app, plus a settings module that the main app cold-reads instead of trusting hardcoded constants. Users can configure recording device, hotkey (capture-style), target language (auto or forced), Simplify→Traditional toggle, whisper model size, compute device (GPU/CPU), and the converter's Python path. Hotkey changes apply live (hook rebuild); device/sample/language/toggle apply next use; model/compute/python-path require a restart, which the app signals.

**Blocked by:** None — can start immediately.

**Status:** ready-for-agent

Spec at `.scratch/settings-gui/spec.md`.

- [ ] Add a settings module exposing load/save/validation with factory defaults mirroring today's hardcoded values; absent/invalid values fall back safely.
- [ ] Refactor the main app to cold-read the settings module at each recording/transcribe/hotkey decision point instead of module-level constants.
- [ ] Add a tray-menu entry that opens a PySide6 settings window bound to the shared settings file.
- [ ] Expose: recording device picker, hotkey capture field, language (auto/override), Simplify→Traditional toggle, model size, compute device, converter Python path.
- [ ] Apply semantics: hotkey rebuilds the hook immediately; restart-required fields (model/compute/python) notify via tray/balloon; others cold-read next use.
- [ ] Introduce the first automated tests (stdlib unittest) focused on the settings module seam: default/absent load, round-trip, invalid-value fallback, behaviour-free dev model/routing decisions.