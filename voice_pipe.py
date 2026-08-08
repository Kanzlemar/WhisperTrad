# voice_pipe.py - recording + Whisper recognition for the WiseTrad-style dictation app
import io
import os
import time
import threading
import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

SAMPLE_RATE = 16000


class WhisperTranscriber:
    def __init__(self, model_size="small", device="cuda", compute_type="float16",
                 backend="whisper", preset=None):
        self.backend = backend
        self.source = model_size
        self.device = device
        self.compute_type = compute_type
        if preset:
            import settings as _s
            info = _s.PRESETS.get(preset)
            if info:
                self.backend = info["engine"]
                if info["source"] is not None:
                    self.source = info["source"]
        if self.backend in ("funasr", "auto"):
            self.model = None
        else:
            self._load_whisper()

    def _load_whisper(self):
        from faster_whisper import WhisperModel
        source = self.source
        if isinstance(source, str) and os.path.isabs(source) and not os.path.isdir(source):
            print("CT2 weights missing at %s, falling back to whisper small" % source)
            source = "small"
        self.model = WhisperModel(source, device=self.device,
                                  compute_type=self.compute_type)

    def transcribe_file(self, wav_path, language=None):
        if self.backend in ("funasr", "auto"):
            from funasr import AutoModel
            if self.model is None:
                from funasr import AutoModel
                self.model = AutoModel(
                    model="iic/SenseVoiceSmall", trust_remote_code=True,
                    device="cuda", dtype="float16", disable_update=True)
            lang = language or "auto"
            res = self.model.generate(input=wav_path, language=lang, use_itn=True)
            raw = res[0]["text"] if res and res[0].get("text") else ""
            import re
            text = re.sub(r"<\|[^|]+\|>", "", raw).replace("\ufeff", "").strip()
            if self.backend == "auto" and raw.startswith("<|en|>"):
                return self.transcribe_file_whisper(wav_path, language="en")
            return text, raw
        return self.transcribe_file_whisper(wav_path, language=language)

    def transcribe_file_whisper(self, wav_path, language=None):
        from faster_whisper import WhisperModel
        if not isinstance(self.model, WhisperModel):
            self._load_whisper()
        segments, info = self.model.transcribe(
            wav_path, language=language, vad_filter=True)
        text = "".join(seg.text for seg in segments).strip()
        return text, info


class Recorder:
    def __init__(self, sample_rate=SAMPLE_RATE):
        self.sample_rate = sample_rate
        self._chunks = []
        self._running = False
        self._stream = None
        self._lock = threading.Lock()

    def start(self):
        self._chunks = []
        self._running = True
        def cb(indata, frames, t, status):
            with self._lock:
                self._chunks.append(indata.copy())
        self._stream = sd.InputStream(
            samplerate=self.sample_rate, channels=1,
            dtype="float32", callback=cb)
        self._stream.start()

    def stop(self):
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        self._running = False

    def get_audio(self):
        with self._lock:
            if not self._chunks:
                return None
            data = np.concatenate(self._chunks, axis=0).flatten()
        return data

    def save_wav(self, path):
        import wave
        data = self.get_audio()
        if data is None:
            return
        data16 = (np.clip(data, -1, 1) * 32767).astype(np.int16)
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.sample_rate)
            w.writeframes(data16.tobytes())


def record_until_external_signal(rec, signal):
    """Record until signal() returns True."""
    rec.start()
    while not signal():
        time.sleep(0.05)
    rec.stop()


if __name__ == "__main__":
    # quick test: record 3 seconds, transcribe
    print("Recording for 3 seconds...")
    rec = Recorder()
    rec.start()
    time.sleep(3)
    rec.stop()
    rec.save_wav(r"C:\Users\kevin\AppData\Local\Temp\opencode\test_rec.wav")
    print("saved, transcribing...")
    tr = WhisperTranscriber()
    text, info = tr.transcribe_file(r"C:\Users\kevin\AppData\Local\Temp\opencode\test_rec.wav")
    print("DETECTED:", info.language)
    print("TEXT:", text)