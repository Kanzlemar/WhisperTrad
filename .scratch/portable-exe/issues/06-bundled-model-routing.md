# 06 ??Bundled model routing + offline fallback

**What to build:** The packaged app loads only the three bundled models (`whisper-large-v2-cantonese`, `whisper-small-cantonese`, `sensevoice`) by local path ??never downloading ??and when a model file is missing it falls back to the bundled `whisper-small-cantonese` instead of attempting a network fetch. The unbundled presets (generic `whisper-small`, `whisper-turbo`) are absent from the bundled GUI and settings.

**Blocked by:** 01 ??Two-root frozen path; 04 ??Remove `converter` key.

**Status:** resolved (verified on main)

## Answer

Implemented; merged into `main` and since taken over by the model registry (`settings` `installed` entries + `model_manager`). Presets resolve checkpoints to local dirs (`.models/...`, bundled under `_internal/model`), and missing whisper weights fall back through `settings.engine_fallback_source()` to the bundled `whisper-small-cantonese` — offline, no host-network download; `packaging/build.py` refuses to build without the local SenseVoice snapshot (`packaging/inputs/sensevoice`). The three bundled presets are the only ones offered in the packaged settings.

- [x] Both whisper loaders read from bundled CT2 checkpoint dirs (no HuggingFace / HF cache)
- [x] SenseVoice loads from a local snapshot dir path (no `model="iic/SenseVoiceSmall"`, no trust_remote_code, no first-run download)
      — annotation: the HF id remains only as a DEV-mode fallback in
      `transcriber._default_sensevoice_loader`; a frozen build raises
      FileNotFoundError instead of downloading, so the bundled app stays
      offline as specified.
- [x] Missing-local-checkpoint fallback routes to bundled `whisper-small-cantonese` (offline, no host network), not to `"small"`
- [x] The bundled GUI / settings only offer the three bundled presets