# 04 — Migrate consumers onto the transcriber

**What to build:** the app's transcription path, its warm-up preload, and its attribution bookkeeping route through the single transcriber module; the benchmark and the experimental spike transcribe through the same module, and their duplicated recorder/model code is deleted.

**Blocked by:** 03 — Transcriber module.

**Status:** resolved

## Answer

Done. All consumers now run through the seam pieces. App startup warms `Transcriber` via `_transcriber.warmup(current_settings())`; the hot path and the status bubble read the completed `transcript.backend_label` instead of side-channel globals. `tools/bench_models.py` runs each clip×preset through `Transcriber(...).transcribe(audio, cfg)` and just measures RTF/VRAM. `voice_pipe.py` is now a thin manual-driving spike over `audio_io.Recorder` + `transcriber.Transcriber` — the spike's own duplicated recorder and model-loading code are deleted. Attribution shows "已貼入 · SenseVoice" / "已貼入 · Whisper large-v2 (Cantonese)" etc., straight from the transcript label.

## Comments

- [x] Warm-up uses the seam, and the seam updates labels as warm-ups run
- [x] Benchmark component is composed from the seam pieces; it weights and measures, and has no engine routing of its own
- [x] The spike's manually-driven recorder sits at the seam; its duplicated recorder/model code is deleted, and its behavior is asserted to be covered by the seam's tests
- [x] Status bubble attribution reads the transcript's backend label, not side-channel globals

- [ ] App dictation behaves identically, with all routing going through the transcriber module.
- [ ] The status bubble / notification attribution label reads the transcript's backend label instead of side-channel globals.
- [ ] The benchmark produces the same transcription output via the module as before.
- [ ] The spike's duplicated recorder and model-loading code are removed.
