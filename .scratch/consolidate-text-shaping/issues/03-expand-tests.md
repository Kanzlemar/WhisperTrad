# Issue 03 — Expand and Migrate Tests

Status: pending

Add comprehensive unit tests for `converter.shape()` and verify all existing tests pass.

## Tasks
- In `test_converter.py`: test `shape()` with Chinese text, English text, disabled conversion, custom OpenCC stub, and colloquial corrections.
- In `test_session.py`: test `Session` with `TextShaper` / `shape()` method as well as legacy fakes.
- In `test_settings.py`: ensure tests for `should_convert` continue to pass cleanly.
- Run full test suite across the repository.
