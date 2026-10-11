# Issue 01 — Consolidate Model Resolution in model_resolution.py

Status: resolved

Add `has_local_model`, `preset_params`, `preset_label`, `PRESETS`, and `PRESET_LABELS` to `model_resolution.py`. Ensure it owns all model queries.

## Resolution
- Added `_PresetTable`, `PRESETS`, `PRESET_LABELS` to `model_resolution.py`.
- Added `preset_params(cfg)`, `preset_label(preset, cfg)`, and `has_local_model(cfg)` directly to `model_resolution.py`.
- All tests in `test_model_resolution.py` pass.
