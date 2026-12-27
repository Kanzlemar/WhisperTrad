# audio_io.py - the seam between the app and the recording hardware.
#
# One place owns the "what inputs exist" knowledge: the device catalogue, the
# deterministic name-resolution rule (sounddevice rejects ambiguous names that
# match several host APIs, so prefer the WASAPI variant), the open/fallback/
# resample ladder (``open_capture`` — used by the recorder and the GUI mic
# test alike), and the recorder.
import threading
import time
import wave

import numpy as np

import timing

_thread_com_ready = threading.local()


def ensure_com_initialized():
    """Give the calling thread a COM apartment before it touches a WASAPI stream.

    PortAudio's WASAPI backend needs an apartment on the thread that opens and
    starts the stream. A thread that has none opens the stream fine and then
    fails every ``start()`` with ``WdmSyncIoctl ... GLE = 0x00000490`` (surfaced
    as ``AUDCLNT_E_UNSUPPORTED_FORMAT``) — measured 0/6 starts without an
    apartment and 6/6 with one. Python threads start with no apartment, and the
    dictation open now runs on a fresh worker thread per press (ADR-0007), so
    the apartment has to be established there rather than inherited.

    Idempotent per thread: S_FALSE and RPC_E_CHANGED_MODE both mean the thread
    already has an apartment, which is all PortAudio needs, so neither is an
    error here. Returns True when the thread is known to have one.
    """
    if getattr(_thread_com_ready, "ready", False):
        return True
    try:
        import ctypes
        ctypes.windll.ole32.CoInitializeEx(None, 0x2)  # STA
    except Exception:
        return False
    _thread_com_ready.ready = True
    return True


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
        timing.mark("query_devices")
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


def _try_open(open_stream, index, rate):
    """One ladder attempt: ``(stream, None)`` or ``(None, exception)``.

    The ladder owns the policy, so a failed attempt is data rather than an
    error here; the caller decides whether it is the last one.
    """
    try:
        return open_stream(index, rate), None
    except Exception as e:  # noqa: BLE001 - the ladder decides what it means
        return None, e


def open_capture(device, sample_rate, open_stream=None, query_devices=None,
                 query_hostapis=None, log=None, cache=None):
    """Open an input stream through the fallback ladder; returns (stream, rate).

    `device` is a settings-style value (``"default"``/name/index). The stream
    is first opened at `sample_rate`; a device that refuses that rate (Windows
    WASAPI passes through only the native rate) is re-opened at its native
    rate, and the caller resamples down in-process; when the native rate also
    fails, the system default device is tried at `sample_rate`. ``None`` is
    returned from no path — the last failure propagates.

    `cache` is the learn-once table (ADR-0006): keyed by ``(device,
    sample_rate)``, it remembers the index and rate that actually opened, so
    every later dictation opens once instead of replaying the ladder. The
    system default device is never cached: "default" means whatever the OS
    picks, so pinning it would be wrong.

    The learned entry is reopened without re-enumerating, which is the point:
    a replug that hands the same index to a different device is opened until
    it fails, and only then re-learned. Verifying the index would cost the
    enumeration the cache exists to avoid.

    One enumeration serves both the device resolution and the native rate; a
    ladder that queried per step would pay the cost it is trying to remove.

    `open_stream(device_index, rate)`, `query_devices()` and
    `query_hostapis()` are injectable (tests fake them); the open_stream
    default builds a sounddevice InputStream (mono float32). Returns the
    opened stream and the rate it was opened at (``== sample_rate`` when no
    resampling is needed). This is the one owner of the ladder: Recorder and
    the GUI mic test both call it.
    """
    log = log or (lambda msg: None)
    if query_devices is None:
        import sounddevice as sd
        query_devices = sd.query_devices
    if query_hostapis is None:
        import sounddevice as sd
        query_hostapis = sd.query_hostapis
    if open_stream is None:
        open_stream = _default_open_stream

    key = (str(device), int(sample_rate))
    learned = cache.get(key) if cache is not None else None
    if learned is not None:
        stream, _ = _try_open(open_stream, learned["index"], learned["rate"])
        if stream is not None:
            timing.mark("open_learned")
            return stream, learned["rate"]
        cache.pop(key, None)      # stale entry: re-learn below

    devices = query_devices()
    try:
        hostapis = query_hostapis()
    except Exception:
        hostapis = []
    timing.mark("query_devices")
    index = resolve_device(device, devices=devices, hostapis=hostapis)
    timing.mark("resolve")

    def remember(rate):
        if cache is not None and index is not None:
            cache[key] = {"index": index, "rate": int(rate)}

    stream, err = _try_open(open_stream, index, sample_rate)
    if stream is not None:
        timing.mark("open_requested")
        remember(sample_rate)
        return stream, sample_rate
    timing.mark("open_requested_failed")
    if index is None:
        raise err

    native = int(devices[index]["default_samplerate"])
    timing.mark("query_native")
    stream, _ = _try_open(open_stream, index, native)
    if stream is not None:
        timing.mark("open_native")
        remember(native)
        return stream, native
    timing.mark("open_native_failed")
    log(f"device {device!r} failed even at its native {native}Hz, "
        "falling back to the default device")
    stream = open_stream(None, sample_rate)   # the last resort propagates
    timing.mark("open_default")
    return stream, sample_rate


def _default_open_stream(device_index, rate):
    """The one sounddevice InputStream factory both owners of the seam share."""
    import sounddevice as sd
    return sd.InputStream(device=device_index, samplerate=rate,
                          channels=1, dtype="float32")


def diagnose_open_times(device, sample_rate=16000, query_devices=None,
                        query_hostapis=None, open_stream=None):
    """Time one open per candidate entry of ``device``, across every host API.

    Dictation opens only the WASAPI variant (``resolve_device``'s rule), so a
    one-shot diagnostic has to answer a different question: does *any* host
    API open this mic quickly once it has gone idle? Returns
    ``(enumeration_ms, rows)`` where each row is
    ``{index, name, hostapi, rate, ms, error}``; a failed open is reported in
    ``error`` rather than raised, because the whole point is the comparison.
    """
    if query_devices is None:
        import sounddevice as sd
        query_devices = sd.query_devices
        query_hostapis = sd.query_hostapis
    if open_stream is None:
        open_stream = _default_open_stream
    ensure_com_initialized()   # runs on its own worker thread (tray action)

    t0 = time.perf_counter()
    devices = query_devices()
    enum_ms = (time.perf_counter() - t0) * 1000.0
    try:
        hostapis = query_hostapis() or []
    except Exception:
        hostapis = []

    norm = str(device or "").lower()
    candidates = [i for i, d in enumerate(devices)
                  if d.get("max_input_channels", 0) > 0
                  and (not norm or norm == "default"
                       or norm in str(d.get("name", "")).lower())]

    rows = []
    for i in candidates:
        d = devices[i]
        api = d.get("hostapi", -1)
        rate = int(d.get("default_samplerate") or sample_rate)
        row = {"index": i, "name": d.get("name", ""),
               "hostapi": hostapis[api]["name"] if 0 <= api < len(hostapis) else "?",
               "rate": rate, "ms": None, "start_ms": None, "error": None}
        t0 = time.perf_counter()
        try:
            stream = open_stream(i, rate)
            row["ms"] = (time.perf_counter() - t0) * 1000.0
            t1 = time.perf_counter()
            try:
                stream.start()
            except Exception:  # noqa: BLE001 - start cost is still data
                pass
            row["start_ms"] = (time.perf_counter() - t1) * 1000.0
            try:
                stream.close()
            except Exception:
                pass
        except Exception as e:  # noqa: BLE001 - a failed probe is the data
            row["ms"] = (time.perf_counter() - t0) * 1000.0
            row["error"] = repr(e)
        rows.append(row)
    return enum_ms, rows


def format_diagnosis(enum_ms, rows):
    """One short line for the bubble: enumeration cost plus each entry's open."""
    parts = ["enum=%.0fms" % enum_ms]
    for row in rows:
        if row["error"] is not None:
            parts.append("%s@%d=FAIL" % (row["hostapi"], row["rate"]))
        else:
            parts.append("%s@%d=%.0f+%.0fms" % (
                row["hostapi"], row["rate"], row["ms"],
                row.get("start_ms") or 0.0))
    return "MIC DIAG " + " ".join(parts)


class Resampler:
    """Streaming band-limited sample-rate converter (windowed-sinc).

    Windows devices often refuse to open at whisper's 16 kHz (WASAPI passes
    through only the native rate), so the recorder captures at the device's
    own rate and this resamples the stream down to 16 kHz in-process. The
    filter state lives between ``process`` calls, so chunk boundaries don't
    create phase glitches: resampling a signal in N chunks is bit-identical
    to resampling it in one call. Pure numpy; works standalone.
    """

    # Half-length of the sinc kernel in taps; 201 taps with a Hann window
    # gives ~-40 dB stopband, plenty against out-of-band aliasing.
    HALF = 100

    def __init__(self, src_rate, dst_rate):
        self._ratio = float(src_rate) / float(dst_rate)  # input samples/output sample
        self._cut = min(0.5, 0.5 / self._ratio)
        self._win = np.hanning(2 * self.HALF + 1)
        self._buf = np.zeros(self.HALF)  # pre-roll silence; gives the filter warm-up
        self._in_start = -self.HALF      # global input index of _buf[0]
        self._out_q = 0                  # global index of the next output sample
        self._n_real = 0                 # real input samples seen (excl. pre-roll)

    def process(self, chunk):
        chunk = np.atleast_1d(np.asarray(chunk, dtype=np.float64)).reshape(-1)
        if chunk.size == 0:
            return np.zeros(0, dtype=np.float64)
        self._buf = np.concatenate((self._buf, chunk))
        self._n_real += chunk.size
        return self._produce(self._n_real)

    def flush(self):
        """Emit the tail: pad with zeros so the final outputs get a full window."""
        if self._n_real == 0:
            return np.zeros(0, dtype=np.float64)
        self._buf = np.concatenate((self._buf, np.zeros(self.HALF)))
        return self._produce(self._n_real)

    def _produce(self, n_real):
        # Output q is centred on input position q*ratio; produce every output
        # whose centre still lands on a real input sample, up to what the
        # buffered window can serve.
        in_end = self._in_start + self._buf.size
        q_last = int(n_real - 1) / self._ratio  # centre of the last output
        q_max = int(np.ceil((in_end - self.HALF) / self._ratio) - 1)
        q_max = min(int(q_last), q_max)
        num = q_max - self._out_q + 1
        if num <= 0:
            return np.zeros(0, dtype=np.float64)
        q = self._out_q + np.arange(num, dtype=np.float64)
        x = q * self._ratio
        center = np.floor(x).astype(np.int64)
        off = np.arange(-self.HALF, self.HALF + 1, dtype=np.float64)
        idx = center[:, None] + off.astype(np.int64)[None, :]
        t = (center[:, None] - x[:, None]) + off[None, :]
        kern = 2 * self._cut * np.sinc(2 * self._cut * t) * self._win[None, :]
        out = np.sum(self._buf[idx - self._in_start] * kern, axis=1)
        self._out_q += num
        new_start = int(np.floor(self._out_q * self._ratio)) - self.HALF
        self._buf = self._buf[new_start - self._in_start:]
        self._in_start = new_start
        return out


class Recorder:
    """Captures mic audio into chunks, then writes a mono wav.

    The InputStream is created on ``start`` (device resolution happens there),
    so the same instance can be re-started across dictations. A device that
    refuses the requested rate (Windows WASAPI passes through only the native
    rate) is re-opened at its native rate and resampled down in-process, so
    the configured mic stays the configured mic.
    """

    def __init__(self, sample_rate=16000, device="default", log=None):
        self.sample_rate = sample_rate
        self.device = device
        self._log = log or (lambda msg: None)
        self._chunks = []
        self._stream = None
        self._resampler = None
        self._level = 0.0
        self._total_samples = 0
        self._lock = threading.Lock()
        self._rate_cache = {}   # learn-once table for open_capture (ADR-0006)

    @property
    def level(self):
        """Smoothed live mic RMS level in ``[0.0, 1.0]`` while recording."""
        return self._level

    @property
    def total_samples(self):
        """Monotonic count of captured samples (never capped by preview window)."""
        with self._lock:
            return self._total_samples

    def _update_level(self, chunk):
        if chunk.size == 0:
            return
        rms = float(np.sqrt(np.mean(chunk * chunk)))
        norm = min(1.0, rms * 6.0)
        if norm > self._level:
            self._level = self._level * 0.4 + norm * 0.6
        else:
            self._level = self._level * 0.78 + norm * 0.22

    def start(self, device=None, sample_rate=None):
        import sounddevice as sd
        ensure_com_initialized()   # a fresh worker thread has no apartment
        self._chunks = []
        self._level = 0.0
        self._total_samples = 0
        device = device if device is not None else self.device
        sample_rate = sample_rate if sample_rate is not None else self.sample_rate
        self.device = device
        self.sample_rate = sample_rate
        self._resampler = None

        def cb(indata, frames, t, status):
            with self._lock:
                chunk = np.asarray(indata, dtype=np.float32)
                if chunk.ndim > 1:
                    chunk = chunk[:, 0]  # mono contract
                if self._resampler is not None:
                    chunk = self._resampler.process(chunk).astype(np.float32)
                else:
                    chunk = chunk.copy()  # snapshot: sounddevice recycles the buffer
                self._update_level(chunk)
                self._total_samples += chunk.size
                self._chunks.append(chunk)

        def open(device_index, rate):
            return sd.InputStream(
                device=device_index, samplerate=rate, channels=1,
                dtype="float32", callback=cb)

        stream, opened = open_capture(device, sample_rate, open_stream=open,
                                      log=self._log, cache=self._rate_cache)
        self._stream = stream
        try:
            if opened != sample_rate:
                self._resampler = Resampler(opened, sample_rate)
                self._log("recorder device %r: %dHz unsupported, opened at "
                          "native %dHz, resampling to %dHz"
                          % (device, sample_rate, opened, sample_rate))
            stream.start()
        except Exception:
            # The ladder only vets ``open``; Pa_StartStream can still fail on a
            # stream it could not vet — a stale WASAPI handle after the device
            # list churned under a long-running process, or a device another
            # client took over. Keep no half-open stream holding the mic, and
            # forget what the ladder learned so the next press re-enumerates
            # and replays the ladder instead of retrying this path, unchanged,
            # until the app is restarted.
            self._close_stream()
            self._resampler = None
            self._rate_cache.pop((str(device), int(sample_rate)), None)
            raise
        timing.mark("stream_start")

    def _close_stream(self):
        """Close and forget the stream, whatever state it is in."""
        stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            stream.stop()
        except Exception:
            pass
        try:
            stream.close()
        except Exception:
            pass

    def stop(self):
        ensure_com_initialized()   # the stream may be torn down off its opener
        self._close_stream()
        self._level = 0.0
        if self._resampler is not None:
            with self._lock:
                tail = self._resampler.flush().astype(np.float32)
            if tail.size:
                self._chunks.append(tail)
            self._resampler = None

    def snapshot_audio(self, max_seconds=None):
        """Non-destructive copy of audio captured so far (optional tail window)."""
        with self._lock:
            if not self._chunks:
                return np.zeros(0, dtype=np.float32)
            data = np.concatenate(self._chunks, axis=0).flatten().astype(np.float32)
        if max_seconds is not None and max_seconds > 0 and self.sample_rate > 0:
            limit = int(round(max_seconds * self.sample_rate))
            if limit > 0 and data.size > limit:
                data = data[-limit:]
        return np.clip(data, -1.0, 1.0)

    def get_audio(self):
        """Return captured audio chunks as a 1D float32 numpy array, or empty array if none."""
        with self._lock:
            if not self._chunks:
                return np.zeros(0, dtype=np.float32)
            data = np.concatenate(self._chunks, axis=0).flatten().astype(np.float32)
        return np.clip(data, -1.0, 1.0)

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