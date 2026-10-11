# Issue 02 — Rewire Consumers to model_resolution

Status: resolved

Rewire `transcriber.py`, `whispertrad.py`, `settings_gui.py`, and `tools/` to import and call `model_resolution` directly instead of through `settings`.

## Resolution
- `transcriber.py`: defaulted `resolver` to `model_resolution`; updated calls to use resolver.
- `whispertrad.py`: imports `model_resolution` for `backend_label`, `has_local_model`, and passes `model_resolution` to `Transcriber`.
- `settings_gui.py`: imports `backend_label`, `preset_label`, `preset_options_for`, `DEFAULT_PRESET` directly from `model_resolution`.
- `tools/bench_models.py` and `tools/convert_whisper_models.py`: imports `PRESETS`, `preset_label`, `PRESET_OPTIONS` from `model_resolution`.
- `test_whispertrad.py`: mocks updated to target `whispertrad.model_resolution`.
- Tests in `test_transcriber.py`, `test_whispertrad.py`, and `test_settings_gui.py` pass.
