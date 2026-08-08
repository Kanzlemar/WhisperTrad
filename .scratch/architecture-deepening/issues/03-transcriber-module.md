# 03 — Transcriber module

**What to build:** the one deep module for turning a wav into text: `transcribe(wav, cfg) → Transcript(text, language, backend_label)` plus a warm-up helper. The engine router (`funasr | whisper | auto`), the model pool, tag/language handling, the `zh` retry, the missing-CT2 fallback and the "which model served me" bookkeeping all live inside; Whisper and SenseVoice become small adapters behind the seam.

**Blocked by:** None — can start immediately.

**Status:** ready-for-agent

- [ ] `transcribe` returns (text, language, backend_label) for every engine: funasr, whisper, auto.
- [ ] The `auto` router bounces English to whisper and keeps non-English on SenseVoice.
- [ ] A funasr failure falls back to whisper-small with a log.
- [ ] A missing local CT2 source resolves to the size string so dictation never bricks.
- [ ] The model pool is an internal detail; callers never touch cache keys or module globals.
- [ ] The whisper `IndexError`→`zh` retry is handled inside.
- [ ] All routing/fallback/bounce/retry rules are proven by unit tests with fake engine adapters — no GPU, no mic.
