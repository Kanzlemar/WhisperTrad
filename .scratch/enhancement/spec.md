# Enhancement Spec: Clipboard Restore, Emoji Typing, and In-Memory Audio

## Goal
Implement three high-impact enhancements:
1. **Clipboard Restore**: Restore the user's prior clipboard content after pasting text in paste mode, so dictation never destroys what was previously copied.
2. **Emoji / Surrogate Pair Typing**: Fix Unicode code points > 0xFFFF in `type` mode by properly sending UTF-16 surrogate pairs through `KEYEVENTF_UNICODE`, preventing `OverflowError` crashes.
3. **In-Memory Audio Processing (Zero-Disk I/O)**: Pass captured audio numpy arrays directly from `Recorder` through `Session` into `Transcriber`, eliminating the intermediate `_tmp.wav` disk write and read latency.

## Architecture & Seams
- **Delivery Seam (`delivery.py`)**:
  - Add `get_clipboard` and `restore_clipboard` parameter/logic to `Delivery`.
  - In `_default_send_unicode`, convert string characters into UTF-16 code units (surrogate pairs when code point > 0xFFFF) before constructing `INPUT` structs with `wScan`.
- **Audio IO & Transcriber Seam (`audio_io.py`, `transcriber.py`, `session.py`)**:
  - `Recorder.get_audio()` returns in-memory float32 mono numpy array.
  - `Transcriber.transcribe(audio, cfg)` accepts either a wav file path or a numpy array.
  - `Session.stop_and_deliver()` grabs audio in-memory and passes it directly to `transcribe()`, skipping `save_wav()` unless explicitly required.
