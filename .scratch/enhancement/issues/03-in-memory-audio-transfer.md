# Issue 03: In-Memory Zero-Disk-IO Audio Transfer

Status: resolved
Type: task

## Context
When dictation finishes, `Session.stop_and_deliver()` saves audio to disk (`_tmp.wav`) via `Recorder.save_wav(self._wav_scratch)`.
Then `Transcriber.transcribe(self._wav_scratch, cfg)` is called, which reads `_tmp.wav` from disk.
Both `faster-whisper` and FunASR (`SenseVoice`) natively support transcribing directly from a NumPy float32 array in memory.
Saving and re-reading from disk incurs unnecessary SSD wear, file lock risks, anti-virus inspection stalls, and 20-100ms extra latency.

## Requirements
- `Recorder.get_audio()`: return concatenated audio chunks as a 1D `numpy.ndarray` (float32, normalized between -1.0 and 1.0) without writing to disk.
- `Transcriber.transcribe(input_data, cfg)`: accept either `str` (wav path) or `numpy.ndarray` (audio samples).
  - When given a numpy array, pass it directly to `faster_whisper.WhisperModel.transcribe(audio_array, ...)` or `funasr.AutoModel.generate(input=audio_array, ...)`.
- `Session.stop_and_deliver()`: fetch audio from `recorder.get_audio()`. If non-empty, pass it directly to `transcriber.transcribe()`.
  - Fallback to `save_wav` if `get_audio` is not supported on a mock/recorder without it, ensuring backward compatibility.

## Acceptance Criteria
- Unit tests verify:
  - `Recorder.get_audio()` returns concatenated float32 mono array matching captured frames.
  - `Transcriber.transcribe()` accepts numpy array and forwards it to underlying engine loader mock.
  - `Session` calls `transcriber.transcribe()` with in-memory audio when available, without needing disk save.
