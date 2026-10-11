# voice_pipe.py - recording + recognition sanity path for WhisperTrad.
# A thin manual-driving spike over the app's real seams (audio_io.Recorder,
# transcriber.Transcriber) — the same behaviour the main app runs, exercised
# by hand from the REPL.
import os
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import model_resolution as _mr  # noqa: E402
import settings as _s  # noqa: E402
from audio_io import Recorder  # noqa: E402
from transcriber import Transcriber  # noqa: E402

SAMPLE_RATE = 16000


class WhisperTranscriber:
    """Dictation engine behind a familiar spike interface.

    Builds a settings cfg from the legacy (backend/size/device) knobs and
    delegates everything to the transcriber module.
    """

    def __init__(self, model_size="small", device="cuda", compute_type="float16",
                 backend="whisper", preset=None):
        import copy
        cfg = copy.deepcopy(_s.DEFAULTS)
        cfg["model"]["device"] = device
        cfg["model"]["compute_type"] = compute_type
        if preset and preset in _mr.PRESETS:
            cfg["model"]["preset"] = preset
        elif backend == "funasr":
            cfg["model"]["preset"] = "sensevoice"
        elif backend == "auto":
            cfg["model"]["preset"] = "auto"
        else:
            cfg["model"]["preset"] = "whisper-small"
        self._cfg = cfg
        self._transcriber = Transcriber(_mr)

    def transcribe_file(self, wav_path, language=None):
        if language:
            self._cfg["language"] = language
        t = self._transcriber.transcribe(wav_path, self._cfg)
        return t.text, SimpleNamespace(language=t.language)


def record_until_external_signal(rec, signal):
    """Record until signal() returns True."""
    rec.start()
    while not signal():
        time.sleep(0.05)
    rec.stop()


if __name__ == "__main__":
    # quick test: record 3 seconds, transcribe
    print("Recording for 3 seconds...")
    rec = Recorder(sample_rate=SAMPLE_RATE)
    rec.start()
    time.sleep(3)
    rec.stop()
    rec.save_wav(sys.argv[1] if len(sys.argv) > 1 else "test_rec.wav")
    tr = WhisperTranscriber()
    text, info = tr.transcribe_file("test_rec.wav")
    print("DETECTED:", info.language)
    print("TEXT:", text)