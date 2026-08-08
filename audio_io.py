# audio_io.py - the seam between the app and the recording hardware.
#
# One place owns the "what inputs exist" knowledge: the device catalogue, the
# deterministic name-resolution rule (sounddevice rejects ambiguous names that
# match several host APIs, so prefer the WASAPI variant), and the recorder.
import threading
import wave

import numpy as np


def list_input_devices():
    """Input devices as [{index, name}]; empty when sounddevice is unavailable."""
    try:
        import sounddevice as sd
    except Exception:
        return []
    try:
        devs = sd.query_devices()
    except Exception:
        return []
    return [{"index": i, "name": d["name"]}
            for i, d in enumerate(devs)
            if d.get("max_input_channels", 0) > 0]


def resolve_device(configured, devices=None, hostapis=None):
    """Map a settings device value to a single sounddevice index, or ``None``.

    sounddevice rejects an ambiguous name that matches several host APIs
    (MME / DirectSound / WASAPI / WDM-KS all share a base name). Accept an
    index, a unique name, otherwise pick the WASAPI variant deterministically.
    ``None``/``"default"`` means the system default input.
    """
    if devices is None:
        import sounddevice as sd
        devices = sd.query_devices()
        try:
            hostapis = sd.query_hostapis()
        except Exception:
            hostapis = []
    if not configured or configured == "default":
        return None
    try:
        idx = int(configured)
        if 0 <= idx < len(devices):
            return idx
    except (TypeError, ValueError):
        pass
    norm = str(configured).lower()
    cand = [i for i, d in enumerate(devices)
            if d.get("max_input_channels", 0) > 0 and norm in d["name"].lower()]
    if not cand:
        return None
    if len(cand) == 1:
        return cand[0]
    if hostapis:
        for i in cand:
            api = devices[i]["hostapi"]
            if 0 <= api < len(hostapis) and "wasapi" in hostapis[api]["name"].lower():
                return i
    return cand[0]


class Recorder:
    """Captures mic audio into chunks, then writes a mono wav.

    The InputStream is created on ``start`` (device resolution happens there),
    so the same instance can be re-started across dictations.
    """

    def __init__(self, sample_rate=16000, device="default", log=None):
        self.sample_rate = sample_rate
        self.device = device
        self._log = log or (lambda msg: None)
        self._chunks = []
        self._stream = None
        self._lock = threading.Lock()

    def start(self, device=None, sample_rate=None):
        import sounddevice as sd
        self._chunks = []
        device = device if device is not None else self.device
        sample_rate = sample_rate if sample_rate is not None else self.sample_rate
        self.device = device
        self.sample_rate = sample_rate
        device = resolve_device(self.device)

        def cb(indata, frames, t, status):
            with self._lock:
                self._chunks.append(indata.copy())

        try:
            self._stream = sd.InputStream(
                device=device, samplerate=self.sample_rate, channels=1,
                dtype="float32", callback=cb)
        except Exception:
            if device is None:
                raise
            self._log("recorder device %r failed at %dHz, falling back to default"
                      % (self.device, self.sample_rate))
            device = None
            self._stream = sd.InputStream(
                device=device, samplerate=self.sample_rate, channels=1,
                dtype="float32", callback=cb)
        self._stream.start()

    def stop(self):
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    def save_wav(self, path):
        with self._lock:
            if not self._chunks:
                return False
            data = np.concatenate(self._chunks, axis=0).flatten()
        data16 = (np.clip(data, -1, 1) * 32767).astype(np.int16)
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.sample_rate)
            w.writeframes(data16.tobytes())
        return True