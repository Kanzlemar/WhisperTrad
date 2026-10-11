# Spec — Strip Model Resolution Pass-Through from Settings

Status: completed

## Problem Statement

When `model_resolution.py` was introduced as the single owner of "which model runs", `settings.py` kept 12 delegate functions, plus constants and re-exports, as a backward-compatibility facade. In addition, `has_local_model(cfg)` awkwardly remained inside `settings.py` even though its entire purpose is inspecting resolved models and local checkpoints.

This leaves:
1. `settings.py` bloated with ~120 lines of shallow pass-through methods (`preset_params`, `resolve_whisper_source`, `bundled_fallback_source`, `bundled_preset_options`, `engine_fallback_source`, `preset_label`, `backend_label`, `preset_for_source`, `installed_preset_options`, `preset_options_for`, `ct2_dir`, `_PresetTable`, etc.).
2. Model resolution knowledge split across two modules: consumers like `whispertrad.py`, `settings_gui.py`, `transcriber.py`, and `tools/` import model facts from `settings` instead of crossing the dedicated `model_resolution` seam.
3. Tests in `test_settings.py` testing model resolution logic rather than settings persistence, schema, and validation.

## Solution

1. **Move model resolution functions into `model_resolution.py`**:
   - Move `has_local_model(cfg)` to `model_resolution.py`.
   - Add `preset_params(cfg)` to `model_resolution.py` (which returns `(engine, source, device, compute_type)`).
   - Ensure `model_resolution.py` provides `preset_label` / `label_of`, `PRESETS`, and `PRESET_LABELS`.
2. **Rewire consumers to use `model_resolution` directly**:
   - `whispertrad.py`: import `model_resolution`, call `model_resolution.backend_label(cfg)`, `model_resolution.has_local_model(cfg)`, and pass `model_resolution` to `Transcriber`.
   - `transcriber.py`: consume `model_resolution` directly for all model queries.
   - `settings_gui.py`: import model resolution facts (`DEFAULT_PRESET`, `backend_label`, `preset_label`, `preset_options_for`) from `model_resolution`.
   - `tools/bench_models.py` & `tools/convert_whisper_models.py`: import from `model_resolution`.
3. **Strip shallow delegates from `settings.py`**:
   - Remove `preset_params`, `resolve_whisper_source`, `bundled_fallback_source`, `bundled_preset_options`, `engine_fallback_source`, `preset_label`, `backend_label`, `preset_for_source`, `installed_preset_options`, `preset_options_for`, `has_local_model`, `ct2_dir`, and `_PresetTable`.
   - `settings.py` focuses purely on configuration defaults, schema validation, registry storage reads/validation (`installed_models`, `installed_entry`, `is_installed`), and atomic persistence.
4. **Update tests**:
   - Move model-resolution tests from `test_settings.py` to `test_model_resolution.py`.
   - Update `test_whispertrad.py` and `test_transcriber.py` to assert against `model_resolution`.
   - Verify all tests pass.
