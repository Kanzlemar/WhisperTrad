# 04 — Migrate consumers onto the transcriber

**What to build:** the app's transcription path, its warm-up preload, and its attribution bookkeeping route through the single transcriber module; the benchmark and the experimental spike transcribe through the same module, and their duplicated recorder/model code is deleted.

**Blocked by:** 03 — Transcriber module.

**Status:** ready-for-agent

- [ ] App dictation behaves identically, with all routing going through the transcriber module.
- [ ] The status bubble / notification attribution label reads the transcript's backend label instead of side-channel globals.
- [ ] The benchmark produces the same transcription output via the module as before.
- [ ] The spike's duplicated recorder and model-loading code are removed.
