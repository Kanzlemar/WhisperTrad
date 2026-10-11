# Issue 03 — Expand and Migrate Tests

Status: resolved

Add comprehensive unit tests for `converter.shape()` and verify all existing tests pass.

## Tasks
- In `test_converter.py`: test `shape()` with Chinese text, English text, disabled conversion, custom OpenCC stub, and colloquial corrections.
- In `test_session.py`: test `Session` with `TextShaper` / `shape()` method as well as legacy fakes.
- In `test_settings.py`: ensure tests for `should_convert` continue to pass cleanly.
- Run full test suite across the repository.

## Resolution
- Expanded `test_converter.py` to cover `TextShaper` dependency injection, `shape()` language and configuration gating, and `should_convert()`.
- Added `test_shaper_interface_called_directly` to `test_session.py`.
- Added glossary entry for Text Shaping in `docs/glossary.md`.
- Ran full test suite across all 403+ tests.
