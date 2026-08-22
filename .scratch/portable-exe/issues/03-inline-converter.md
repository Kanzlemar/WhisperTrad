# 03 ??Inline converter (drop subprocess)

**What to build:** The Simplified?�Traditional conversion runs as a plain in-process function call. Remove the 4-byte-length-framed stdio subprocess protocol; the `TradConverter`/`converter.python_exe`+`script` wiring disappears and `converter.convert(text)` (OpenCC `s2hk` + `POST_FLAG` table) is called directly in the session pipeline.

**Blocked by:** None ??can start.

**Status:** resolved (verified on main)

## Answer

Implemented; merged into `main`. `converter.py` is a plain in-process module (OpenCC `s2hk` + `POST_FIX`); `session` calls `converter.convert(text)` directly — no `subprocess`/4-byte-framing protocol anywhere in the dictation path. `test_converter.py` pins the POST_FIX-after-OpenCC behaviour over the known phrases.

- [x] No `subprocess.Popen` of `converter.py` anywhere in the dictation path
- [x] `convert(text)` (the pure function, OpenCC `s2hk` + `POST_FIX`) runs in-process and is reusable from `session`
- [x] Tests cover the `POST_FIX`-after-OpenCC behaviour over the known phrases