# Issue 03 — Remove Shallow Modules

Status: resolved

Delete `hotkey_decision.py`, `gestures.py`, `test_hotkey_decision.py`, and `test_gestures.py`. Verify clean imports across codebase.

## Resolution
- Deleted `hotkey_decision.py` and `test_hotkey_decision.py`.
- Deleted `gestures.py` and `test_gestures.py`.
- Removed unused import in `test_whispertrad.py`.
- Ran full test suite (400 tests), all passing cleanly.
