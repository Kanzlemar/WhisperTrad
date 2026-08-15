# 01 — Configured-model label consolidated in the settings module

**What to build:** "which model is active" has one implementation instead of two divergent copies. The settings module's existing label function is the single owner — including the `installed:` registry labels it already handles — and the transcriber's duplicate formatting copy is deleted. The tray title, warmup log and ready notification all use the settings-module function, and the settings GUI reads the same string without importing model-loading code. The transcriber keeps its result attribution label (which engine served a transcript) untouched, and its public surface shrinks by the display method. No visible label text changes anywhere.

**Blocked by:** None — can start immediately.

**Status:** resolved

## Answer

Implemented on `main`. `settings.backend_label` is the single owner of the configured-model string (settings.py); `Transcriber.backend_detail` was deleted (transcriber.py) — its three callers (tray title, warmup log, ready notification in `whispertrad.py`) and the settings GUI now all read `settings_mod.backend_label(cfg)`. The transcriber keeps only its per-transcript result attribution (`_whisper_label` / `Transcript.backend_label`). Its duplicate backtest block was removed; the surviving pins live in `test_settings.py`.

## Comments

- [x] Transcriber's duplicate label implementation deleted; display callers use the settings-module function
- [x] Tray title (`_start_tray`), warmup log (`_warmup_models`), ready notification and `log("Model: ...")` all produce identical strings via one function
- [x] Settings GUI reads the label from the settings module without importing model-loading code
- [x] One surviving test file (`test_settings.py`) pins the label strings for every engine/preset branch; `BackendDetailTest` deleted

- [ ] Transcriber's duplicate label implementation deleted; its display callers switch to the settings module function
- [ ] Tray title, warmup log and ready notification all produce identical strings to today
- [ ] Settings GUI reads the label from the settings module without importing model-loading code
- [ ] One surviving test file pins the label strings for every engine/preset branch (incl. `installed:` labels); the mirror suite is deleted