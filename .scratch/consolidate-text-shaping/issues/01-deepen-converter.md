# Issue 01 — Deepen converter.py into a Text Shaping Module

Status: resolved

Deepen `converter.py` to own both the conversion policy (`should_convert`) and execution (`shape`, `convert`).

## Tasks
- Add `should_convert(cfg, language)` to `converter.py`.
- Add `TextShaper` class with `shape(text, language="", cfg=None)` and `convert(text)`.
- Expose module-level `shape(text, language="", cfg=None)` and `should_convert(cfg, language)` alongside existing `convert(text)` and `POST_FIX`.
- Handle edge cases: `cfg=None`, missing language, non-Chinese language, `convert_to_traditional=False`.

## Resolution
- Implemented `TextShaper` class and module-level `shape(text, language, cfg)` and `should_convert(cfg, language)`.
- Retained backward-compatible `convert(text)` and `POST_FIX`.
- Tested and verified clean imports and execution.
