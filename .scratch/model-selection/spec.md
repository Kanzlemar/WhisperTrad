# Spec — WhisperTrad Model Presets (multi-model selection)

Status: ready-for-agent

## Problem Statement

WhisperTrad is an offline Windows voice-dictation tool (Ctrl+Win toggle: record, stop, transcribe Cantonese + English, convert to HK Traditional, paste into the focused window). Today the transcription model is effectively pinned by a single `settings.json` `model` block: `backend` is `whisper | funasr | auto`, and for whisper there is only a `size` knob (`small`/`medium`/...).

The user speaks mostly Cantonese but mixes in English inserts. SenseVoiceSmall is the best Cantonese model tried (fast, natural), but it hears English poorly; stock Whisper handles English better but rewrites Cantonese into book Mandarin. None of the models the user actually wants to compare can be selected without hand-editing JSON:

- `alvanlii/whisper-small-cantonese` (most-downloaded HF Cantonese fine-tune)
- `simonl0909/whisper-large-v2-cantonese` (larger Cantonese fine-tune)
- Whisper `large-v3-turbo` (best-mixed-English stock checkpoint)

Two of those are native Hugging Face whisper checkpoints that **faster-whisper cannot load as-is**, so they are not merely unselectable — they are unusable without conversion to CTranslate2. There is no benchmark harness to measure whether any candidate actually improves mixed Cantonese+English over SenseVoiceSmall, and no GUI to switch models cleanly.

## Solution

Add a **model preset** concept surfaced as a single dropdown in the existing Settings GUI. A preset is a named, fully-specified transcription model; picking one changes what the app loads and runs. No JSON hand-editing, no source edit; the next dictation picks it up without an app restart.

The five presets:

| Preset | Engine | Source |
|---|---|---|
| `sensevoice` (default) | SenseVoiceSmall (funasr) | ModelScope cache |
| `whisper-small` | faster-whisper `small` | HF cache |
| `whisper-turbo` | faster-whisper `large-v3-turbo` | HF cache |
| `whisper-small-cantonese` | faster-whisper | local CTranslate2 dir (from `alvanlii/whisper-small-cantonese` conversion) |
| `whisper-large-v2-cantonese` | faster-whisper | local CTranslate2 dir (from `simonl0909/whisper-large-v2-cantonese` conversion) |

Supporting tooling ships in the same change:

1. **A conversion tool** that downloads each HF fine-tune once, converts it to CTranslate2, and writes it to a local `.models/` directory the app reads. Both Cantonese fine-tunes thus become first-class presets.
2. **A comparison tool** that runs a folder of test clips through a given preset set and reports per-clip text, real-time factor (RTF), and peak VRAM — so the user can A/B models on their own recordings.

Everything is read live from `settings.json` (the established cold-read convention); switching preset after the app is running loads that model lazily on the next hotkey cycle (no restart needed).

## User Stories

1. As a user who dictates mostly in Cantonese, I want to keep SenseVoiceSmall as the default, so that day-to-day dictation keeps today's accurate, fast Cantonese.
2. As a user who mixes English words into Cantonese speech, I want to try `whisper-small-cantonese`, so that I can see whether a Cantonese-trained whisper keeps both dialects usable.
3. As a user, I want to try `whisper-large-v2-cantonese`, so that I can judge whether a bigger Cantonese fine-tune outweighs its slower load.
4. As a user, I want to try Whisper `large-v3-turbo`, so that I can see how stock English cadence behaves on our mixed speech.
5. As a user, I want a single dropdown listing all five presets in the Settings GUI, so that I don't hand-edit `settings.json`.
6. As a user, I want the chosen preset to persist across app restarts, so that I don't re-pick it every launch.
7. As a user, I want a preset switch without restarting the app, so that I can flip models mid-session.
8. As a user, I want to see which model actually produced the last transcription in the status bubble and log, so that I can attribute output differences.
9. As a user, I want the two Cantonese whisper presets to be pre-converted and locally cached, so that the app never downloads weights at dictation time.
10. As a user, I want the app to keep working even if a preset's local conversion is missing (fall back to `whisper-small` and tell me via the existing notify path), so that a half-finished setup never bricks dictation.
11. As a developer, I want a script to (re)convert the two HF Cantonese whispers once for this machine, so that I can provision the `.models/` directory reproducibly.
12. As a developer, I want the conversion to be idempotent and cheap to re-run, so that I can refresh a corrupted or updated checkpoint.
13. As a developer, I want the conversion output to live in a git-ignored directory, so that multi-GB weights never enter the repository.
14. As a user, I want a comparison tool that runs the same test clips through a chosen set of presets, so that I can A/B accuracy on my own samples.
15. As a user, I want the comparison tool to show per-clip text, RTF (speed), and approximate VRAM, so that my choice weighs quality vs resources.
16. As a user, I want the tool to reuse already-downloaded weights and skip re-conversion, so that benchmarks don't re-download gigs each run.
17. As a user, I want `auto` (`SenseVoice` first, English → Whisper) to keep working from `settings.json` even though it is not a GUI option, so that current power-user setups keep working.
18. As a developer, I want the settings-module preset logic unit-tested (valid/invalid/fallback/derivation), so that the schema contract is pinned.
19. As a user, I want all preset decisions (backend, source, mapping) to live in the settings module, so that GUI and main app never diverge on ["which model is active"].
20. As the developer of the experiment, I want the whole change to live on a dedicated `try-whisper-models` branch, so that a bad model choice doesn't pollute the clean mainline.

Note: the raw require `git checkout -b try-whisper-models` from a clean main is an implementation-time step, not a spec behaviour.

## Implementation Decisions

### New settings schema (source of truth: the settings module)
A new optional field `model.preset` joins the existing `model` block. Valid values are exactly the five names in the Solution table. The block keeps `device` / `compute_type` (semantics unchanged; CPU still derives `int8`). The old `model.size` / `model.backend` key position: `preset` becomes authoritative; `backend` becomes derived and retained only for back-compat with legacy files (`auto` still parses and works out of the GUI).

Proto shape (from the grilling session) — the mapping that matters:

```
PRESETS = {
  "sensevoice":               ("funasr",  None),                      # SenseVoiceSmall
  "whisper-small":            ("whisper", "small"),                   # HF size string
  "whisper-turbo":            ("whisper", "large-v3-turbo"),
  "whisper-small-cantonese":  ("whisper", CT2_DIR / "whisper-small-cantonese"),
  "whisper-large-v2-cantonese":("whisper", CT2_DIR / "whisper-large-v2-cantonese"),
}
```

`CT2_DIR` resolves to `<repo>/.models/` (declared in the settings module, single place). The settings module exposes a pure function (e.g. `preset_params(cfg) -> (engine, source, device, compute_type)`) that the main app and voice_pipe both call. Device/compute logic is unchanged (cuda → float16; cpu → int8).

### Main app (main plugin of the change)
- `_warmup_models` and `transcribe_wav` route by the effective preset instead of `backend` alone.
- Whisper/SenseVoice handles are cached **keyed by preset** (a dict, e.g. `model_pools[preset]`). Switching preset in the settings does not reload anything; the next dictation lazy-loads the requested preset. Warm-up preloads only the currently selected preset at startup.
- The "transcribed" log line and the done-bubble already print the serving engine label (`SenseVoiceSmall` vs `faster-whisper`); extend that label to include the full preset name (e.g. `faster-whisper large-v3-turbo`, `faster-whisper small-cantonese`).
- Missing local CT2 preset: transparent fallback to `whisper-small` at load time + a `log()`/notify line telling the user to run the conversion script — the same defensive pattern the settings module already uses.

### Settings GUI
- Replace the Backend dropdown with a single **Model** dropdown listing the five preset names (friendly labels). On save it writes `model.preset` via the existing settings-module save path.
- The GUI stays a tray-launched subprocess that cold-reads/writes the shared JSON — no new state channel.
- Restart is NOT required for a preset change (lazy-load covers it); the GUI/app does not need to raise the existing "restart required" notice for this field.

### Conversion tool (`tools/convert_whisper_models.py`)
- Takes a preset name (`whisper-small-cantonese` | `whisper-large-v2-cantonese`), downloads the HF weights via the transformers loader, runs the ctranslate2 `WhisperConverter`, and writes the CTranslate2 checkpoint to `.models/<preset>/`.
- Requires `transformers` (install hint printed if missing) and must run under the Python 3.10 interpreter. Uses the existing ctranslate2 dependency that faster-whisper brings ("no new runtime deps").
- Idempotent: skips an already `present` target dir unless `--force`.
- `voice_pipe.py` preset-driver spike stays the manual sanity path (read-only); all automated test weight stays in the settings module.

### Comparison tool (implements the `preset` list)
- A `tools/bench_models.py`: input = a directory of user-recorded wav clips; argument = a comma-separated preset list; output = a per-clip × per-preset table (text, RTF, approx peak VRAM) sorted for eyeballing the mixed Cantonese+English samples.
- Reuses the same preset caching in the main app where cheap; never re-downloads a model already in HF/cache or `.models/`.

### Repository conventions
- `.gitignore` gains `.models/`.
- The change is developed on `try-whisper-models` branched from a clean `main` (the in-flight hotkey-gesture work lands first).

## Testing Decisions

- **What makes a good test:** assert external behaviour through the settings module's public interface only — never through GUI pixels or model-loading internals. The core contract = "the effective engine (and source) that the app would use derives uniquely and safely from each preset value; anything invalid collapses to the default with no crash".
- **Module under test:** `settings` (the single agreed seam). Prior art: the existing `test_settings.py` suite (stdlib `unittest`, injected file path, no runtime deps) — the preset tests extend the same classes and helpers.
- **Cases in scope for the seam:**
  - absent `preset` → `sensevoice` default, `backend` still derived/legacy.
  - each of the five valid presets maps (`engine`, `source`) correctly, and `device/cpu` compute-type derivation is unchanged.
  - unknown `preset` string → silent fallback to `sensevoice` (mirrors today's `test_invalid_model_backend_falls_back`).
  - round-trip: saving a preset then reloading preserves it.
- **Out of automated scope:** GUI rendering, tray/hook, CTranslate2 conversion quality, and actual model accuracy. Those live in manual/dev checks (conversion script run once, `voice_pipe.py` live check, and the bench CI rendering).

## Out of Scope

- Adding `auto` to the GUI (it remains valid in `settings.json` but not user-pickable in this change).
- Adding new models beyond the five presets (that's a data-entry exercise in the same `PRESETS` table later).
- Downloading or auto-updating models from the GUI ("model provisioning" stays out, per the settings GUI spec).
- Packaging these weights into the portable exe (`docs/SPEC-portable-exe.md` owns bundling into `_internal/model`); `.models` here is the dev-loop layout.
- Changing the default away from SenseVoiceSmall, converting the whole app to whisper — the preset alone is the scope.
- Localization of the GUI, on-the-dot tuning of the bubble/tray rendering.

## Further Notes

- GPU: RTX 3080 10GB VRAM confirmed by the user in the grilling session — loading SenseVoiceSmall (~0.5 GB) alongside `whisper-large-v2-cantonese` (~3 GB fp16) is fine; VRAM is **not** a constraint for this experiment.
- Verified contra-indicators: `iic/SenseVoiceLarge` **does not exist** on ModelScope (404 on API; the README's "Large" only refers to unreleased research checkpoints). No SenseVoice-large preset — hence the default stays small.
- The Cantonese fine-tune download sizes: `whisper-small-cantonese` ≈ 500 MB fp16, `whisper-large-v2-cantonese` ≈ 3 GB fp16, `large-v3-turbo` ≈ 1.5 GB. First conversion is a one-time per-machine cost.
- The `alvanlii/whisper-small-cantonese` and `simonl0909/whisper-large-v2-cantonese` fine-tunes keep standard whisper architectures; CTranslate2 conversion of stock fine-tunes is expected to work out-of-the-box.
- Feedback inputs are the user's own recordings (home-envelope: 2-3 mixed Cantonese+English clips) recorded into a `test` folder before running the bench.