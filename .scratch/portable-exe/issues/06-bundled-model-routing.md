# 06 ??Bundled model routing + offline fallback

**What to build:** The packaged app loads only the three bundled models (`whisper-large-v2-cantonese`, `whisper-small-cantonese`, `sensevoice`) by local path ??never downloading ??and when a model file is missing it falls back to the bundled `whisper-small-cantonese` instead of attempting a network fetch. The unbundled presets (generic `whisper-small`, `whisper-turbo`) are absent from the bundled GUI and settings.

**Blocked by:** 01 ??Two-root frozen path; 04 ??Remove `converter` key.

**Status:** done (impl on branch Portable)

- [ ] Both whisper loaders read from bundled CT2 checkpoint dirs (no HuggingFace / HF cache)
- [ ] SenseVoice loads from a local snapshot dir path (no `model="iic/SenseVoiceSmall"`, no trust_remote_code, no first-run download)
- [ ] Missing-local-checkpoint fallback routes to bundled `whisper-small-cantonese` (offline, no host network), not to `"small"`
- [ ] The bundled GUI / settings only offer the three bundled presets