# Issue 02 — Rewire session.py, settings.py, and whispertrad.py

Status: resolved

Rewire consumers to use the unified `shape()` seam from `converter.py`.

## Tasks
- In `session.py`: `Session.stop_and_deliver()` calls `self._converter.shape(text, transcript.language or "", cfg)` if available. If not available (e.g. legacy test fake), fall back to `self._should_convert(cfg, lang)` + `self._converter.convert(text)`.
- Make `should_convert` optional in `Session.__init__`.
- In `settings.py`: delegate `should_convert` to `converter.should_convert`.
- In `whispertrad.py`: pass `converter=converter` and omit `should_convert=settings_mod.should_convert`.

## Resolution
- `session.py`: `Session` now directly delegates shaping to `converter.shape(text, language, cfg)` when available, while gracefully supporting injected legacy `should_convert` callables.
- `settings.py`: `should_convert` delegates to `converter.should_convert`.
- `whispertrad.py`: `Session` wiring no longer passes `should_convert`.
- All 108 tests across `test_session.py`, `test_settings.py`, and `test_whispertrad.py` pass.
