# 01 — WhisperTrad Model Presets (multi-model selection)

**What to build:** a `model.preset` concept with five named presets (SenseVoice = default) pickable from a single Settings-GUI dropdown, live without restart; a CTranslate2 conversion tool for the two Hugging Face Cantonese whisper fine-tunes into a git-ignored `.models/` directory; and a comparison tool that benches a set of presets on user-recorded test clips (text + RTF + VRAM). Preset logic lives entirely in the settings module behind the one existing test seam.

**Blocked by:** `main` must be clean first — the in-flight hotkey-gesture work lands before `git checkout -b try-whisper-models`.

**Status:** resolved

## Answer

Implemented on `main` (the work landed directly on main rather than on the `try-whisper-models` branch the spec proposed). `settings.py` owns `PRESETS` (sensevoice, whisper-small, whisper-turbo, whisper-small-cantonese, whisper-large-v2-cantonese, plus the json-only legacy `auto`) and `preset_params(cfg) -> (engine, source, device, compute_type)`, with legacy `backend` migration (whisper→whisper-small, funasr→sensevoice, auto kept), unknown-preset fallback, CPU int8 derivation unchanged, `.gitignore` `.models/`, and `CT2_DIR` = `.models/`. One deliberate deviation: `DEFAULT_PRESET` is `whisper-large-v2-cantonese`, not the spec's `sensevoice` — the user benched the candidates and chose that as the day-to-day default.

The transcriber routes `transcribe(wav, cfg)` and `warmup(cfg)` through `preset_params`, pools whisper handles keyed by resolved (source, device, compute_type) so switching presets lazy-loads on the next use (no restart), attributes each `Transcript` with the friendly preset label (e.g. "Whisper large-v2 (Cantonese)"), and the missing-CT2 fallback (`resolve_whisper_source` → faster-whisper small) logs "run tools/convert_whisper_models.py …" to fix. The settings GUI's 模型 page is a single Model dropdown (five presets) writing `model.preset` via `preset_options_for`/`save_settings`; the tray/bubble/log label uses `backend_label(cfg)`.

`test_settings.py` pins the seam: legacy-backend migration (whisper/funasr/auto), invalid-backend and invalid-preset fallback, per-preset engine mapping, sensevoice + HF-whisper + local-CT2 param resolution, CPU int8 derivation, preset-for-source attribution, and bundled-options gating. `tools/convert_whisper_models.py` (idempotent, `--force`, transformers hint, writes `.models/<preset>/`) and `tools/bench_models.py` (per-clip × preset text/RTF/VRAM table) shipped. Manual verification done on this machine: `.models/` holds converted `whisper-small-cantonese` + `whisper-large-v2-cantonese`, and the mixed Cantonese+English bench informed the default choice.

## Comments

- [x] Settings module: `model.preset` (5 values) + pure `preset_params()` mapping (engine, source, device, compute_type); `backend` derived/kept for legacy `auto`; CPU compute derivation unchanged; unknown preset falls back to the default
- [x] `test_settings.py` at the single seam: default/absent `preset`, per-preset engine+source mapping, cpu int8 derivation, unknown-preset fallback, save/load round-trip, legacy-backend migration, preset-for-source attribution
- [x] Main app routing: `_warmup_models` / `transcribe_wav` route by effective preset (via the transcriber seam); whisper handles pooled by resolved source so a preset switch lazy-loads on next use; done-bubble/log label shows the full preset name; missing local CT2 preset falls back to whisper-small with a notify/log line
- [x] Settings GUI: single Model dropdown (five friendly labels) writing `model.preset` via the existing save path; no restart-required handling for this field
- [x] `tools/convert_whisper_models.py`: downloads the two HF fine-tunes, runs ctranslate2 `WhisperConverter` into `.models/<preset>/`, idempotent (`--force`), prints a transformers install hint if missing, no new runtime deps
- [x] `.gitignore` gains `.models/`
- [x] `tools/bench_models.py`: runs a user-specified preset set over a folder of clips; per-clip × preset text, RTF, and approx peak VRAM; reuses cached weights
- [x] Manual verification (done locally): conversions run into `.models/`, fine-tunes smoke-tested, bench results informed the (deviating) default preset

Spec at `.scratch/model-selection/spec.md`.

- [ ] Settings module: add `model.preset` (5 values) + pure `preset_params()` mapping (engine, source, device, compute_type); derive/keep `backend` for legacy `auto`; CPU compute derivation unchanged; unknown preset falls back to `sensevoice`.
- [ ] Extend `test_settings.py` at the single seam: default/absent `preset`, per-preset engine+source mapping, cpu int8 derivation, unknown-preset fallback, save/load round-trip.
- [ ] Main app: route `_warmup_models` / `transcribe_wav` by effective preset; cache model handles keyed by preset (switch preset lazy-loads on next use, no restart); extend the done-bubble/log engine label with the full preset name; missing local CT2 preset falls back to `whisper-small` with a notify line.
- [ ] Settings GUI: replace Backend dropdown with a single Model dropdown (five friendly labels) writing `model.preset` via the existing save path; no restart-required handling for this field.
- [ ] `tools/convert_whisper_models.py`: download the two HF fine-tunes, run ctranslate2 `WhisperConverter` into `.models/<preset>/`, idempotent (`--force`), prints transformers install hint if missing, runs on Python 3.10 with no new runtime deps.
- [ ] `.gitignore`: add `.models/`.
- [ ] `tools/bench_models.py`: run a user-specified preset set over a folder of clips; output per-clip × preset text, RTF, and approx peak VRAM; reuses existing cached weights, never re-downloads.
- [ ] Manual verification (not automated): run conversion once, smoke `voice_pipe.py` live check for both fine-tunes, then bench the user's mixed Cantonese+English clips across the five presets.