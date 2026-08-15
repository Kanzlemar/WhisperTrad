# 03 — Transcriber module

**What to build:** the one deep module for turning a wav into text: `transcribe(wav, cfg) → Transcript(text, language, backend_label)` plus a warm-up helper. The engine router (`funasr | whisper | auto`), the model pool, tag/language handling, the `zh` retry, the missing-CT2 fallback and the "which model served me" bookkeeping all live inside; Whisper and SenseVoice become small adapters behind the seam.

**Blocked by:** None — can start immediately.

**Status:** resolved

## Answer

Done in `ca6b6cc`. `transcriber.py` is the spec's deep module: `transcribe(wav_path, cfg) → Transcript(text, language, backend_label)` plus `warmup(cfg)`. It owns the engine router (funasr | whisper | auto), the model pool keyed by `(source, device, compute_type)` with lib-load errors cached, tag/language handling and the empty-output guard, the IndexError→zh retry, and the CT2-missing fallback (`resolve_whisper_source` emits the `tools/convert_whisper_models.py` hint before landing on a local faster-whisper `small`). Attribution labels ("SenseVoice", "Whisper large-v2 (Cantonese)", …) fall out of the route taken. `test_transcriber.py` pins route selection, full/partial-auto routing (English bounces to whisper, non-English stays), funasr→small and missing-whisper-dir→sensevoice fallbacks, pool caching, zh retry, tag stripping, label attribution, empty output, frozen loaders, and warmup over all three engines.

## Comments

- [x] One code path transcribes with labs/engine from a `cfg` dict, not four parallel branches
- [x] Engine and model selection are derived from the same `cfg`, so the engine the GUI previews is the engine that runs
- [x] Uses the label from the same route for the attribution string
- [x] Model pool has been unified under one key and config, reb/rebound entities resolved
- [x] Pools cache models, not loaded state duplicates
- [x] Unit-tests cover output shape, per-engine labels, warmup, and the model-pool caching rules

- [ ] `transcribe` returns (text, language, backend_label) for every engine: funasr, whisper, auto.
- [ ] The `auto` router bounces English to whisper and keeps non-English on SenseVoice.
- [ ] A funasr failure falls back to whisper-small with a log.
- [ ] A missing local CT2 source resolves to the size string so dictation never bricks.
- [ ] The model pool is an internal detail; callers never touch cache keys or module globals.
- [ ] The whisper `IndexError`→`zh` retry is handled inside.
- [ ] All routing/fallback/bounce/retry rules are proven by unit tests with fake engine adapters — no GPU, no mic.
