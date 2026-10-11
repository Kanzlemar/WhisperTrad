# Issue 02 — Rewire session.py, settings.py, and whispertrad.py

Status: pending

Rewire consumers to use the unified `shape()` seam from `converter.py`.

## Tasks
- In `session.py`: `Session.stop_and_deliver()` calls `self._converter.shape(text, transcript.language or "", cfg)` if available. If not available (e.g. legacy test fake), fall back to `self._should_convert(cfg, lang)` + `self._converter.convert(text)`.
- Make `should_convert` optional in `Session.__init__`.
- In `settings.py`: delegate `should_convert` to `converter.should_convert`.
- In `whispertrad.py`: pass `converter=converter` and omit or maintain `should_convert=converter.should_convert`.
