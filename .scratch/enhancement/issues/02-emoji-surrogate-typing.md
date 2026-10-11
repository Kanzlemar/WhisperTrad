# Issue 02: Fix Emoji / Surrogate Pair Typing Overflow in Type Mode

Status: resolved
Type: task

## Context
In `delivery.py`, `_default_send_unicode` iterates over characters and sets `i.u.ki.wScan = ord(char)`.
For Unicode characters outside the Basic Multilingual Plane (BMP, code point > 0xFFFF), such as emojis (`🎙️`, `😂`, `🎉`, etc.) or supplementary CJK characters:
`ord(char)` exceeds 65535 (`wt.WORD` max value 0xFFFF).
This causes ctypes `OverflowError: int too long to convert` or silent truncated keystrokes, crashing the type delivery.

## Requirements
- Split non-BMP Unicode characters into UTF-16 surrogate pairs (high surrogate: 0xD800-0xDBFF, low surrogate: 0xDC00-0xDFFF) or encode characters directly as UTF-16 code units.
- Send each 16-bit code unit via `KEYEVENTF_UNICODE` with `wScan = code_unit`.
- Windows SendInput natively handles UTF-16 surrogate pairs when sent in sequence.
- Add test coverage for strings containing emojis and BMP text.

## Acceptance Criteria
- Unit tests verify:
  - Strings with emojis produce the correct pairs of 16-bit scan codes without throwing OverflowError.
  - Normal BMP characters still produce single scan codes.
