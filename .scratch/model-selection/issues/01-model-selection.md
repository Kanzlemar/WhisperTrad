# 01 — WhisperTrad Model Presets (multi-model selection)

**What to build:** a `model.preset` concept with five named presets (SenseVoice = default) pickable from a single Settings-GUI dropdown, live without restart; a CTranslate2 conversion tool for the two Hugging Face Cantonese whisper fine-tunes into a git-ignored `.models/` directory; and a comparison tool that benches a set of presets on user-recorded test clips (text + RTF + VRAM). Preset logic lives entirely in the settings module behind the one existing test seam.

**Blocked by:** `main` must be clean first — the in-flight hotkey-gesture work lands before `git checkout -b try-whisper-models`.

**Status:** ready-for-agent

Spec at `.scratch/model-selection/spec.md`.

- [ ] Settings module: add `model.preset` (5 values) + pure `preset_params()` mapping (engine, source, device, compute_type); derive/keep `backend` for legacy `auto`; CPU compute derivation unchanged; unknown preset falls back to `sensevoice`.
- [ ] Extend `test_settings.py` at the single seam: default/absent `preset`, per-preset engine+source mapping, cpu int8 derivation, unknown-preset fallback, save/load round-trip.
- [ ] Main app: route `_warmup_models` / `transcribe_wav` by effective preset; cache model handles keyed by preset (switch preset lazy-loads on next use, no restart); extend the done-bubble/log engine label with the full preset name; missing local CT2 preset falls back to `whisper-small` with a notify line.
- [ ] Settings GUI: replace Backend dropdown with a single Model dropdown (five friendly labels) writing `model.preset` via the existing save path; no restart-required handling for this field.
- [ ] `tools/convert_whisper_models.py`: download the two HF fine-tunes, run ctranslate2 `WhisperConverter` into `.models/<preset>/`, idempotent (`--force`), prints transformers install hint if missing, runs on Python 3.10 with no new runtime deps.
- [ ] `.gitignore`: add `.models/`.
- [ ] `tools/bench_models.py`: run a user-specified preset set over a folder of clips; output per-clip × preset text, RTF, and approx peak VRAM; reuses existing cached weights, never re-downloads.
- [ ] Manual verification (not automated): run conversion once, smoke `voice_pipe.py` live check for both fine-tunes, then bench the user's mixed Cantonese+English clips across the five presets.