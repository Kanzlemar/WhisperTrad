# Issue 03 — Strip Settings Delegates and Migrate Tests

Status: resolved

Strip thin pass-through delegates from `settings.py`. Ensure model resolution tests test `model_resolution.py` directly, and `settings.py` only tests configuration schema/persistence.

## Resolution
- Deleted shallow pass-through methods and `_PresetTable` view from `settings.py` (`preset_params`, `resolve_whisper_source`, `bundled_fallback_source`, `bundled_preset_options`, `engine_fallback_source`, `preset_label`, `backend_label`, `preset_for_source`, `installed_preset_options`, `preset_options_for`, `has_local_model`, `ct2_dir`).
- `test_settings.py`: points to `model_resolution` for model facts and tests configuration validation independently.
- `test_model_resolution.py`: verified and tested `PRESETS`, `PRESET_LABELS`, `preset_params`, and `preset_label` on `model_resolution`.
- Full test suite (399 tests) passes cleanly.
