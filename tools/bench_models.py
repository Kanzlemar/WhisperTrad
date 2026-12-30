# bench_models.py — A/B comparison of WhisperTrad presets over a folder of
# user-recorded clips. Outputs, per clip x preset: transcription text, RTF
# (inference seconds / audio seconds) and approx CUDA VRAM.
#
# Run under Python 3.10, e.g.:
#   <py310> tools/bench_models.py --clips bench --presets whisper-small-cantonese,sensevoice
#
# Each (clip, preset) gets a fresh Transcriber so the model is loaded cold and
# peak VRAM is attributable to that preset alone. Model weights are never
# re-downloaded: whisper presets reuse the HF cache or the `.models/`
# conversions; SenseVoice reuses the ModelScope cache.
import argparse
import copy
import glob
import os
import sys
import tempfile
import time
import wave

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import model_resolution  # noqa: E402
import settings  # noqa: E402
from transcriber import Transcriber  # noqa: E402

_PRESET_ORDER = model_resolution.PRESET_OPTIONS

TEMP_DIR = tempfile.mkdtemp(prefix="whispertrad-bench-")


def _audio_seconds(path):
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except Exception:
        return 0.0


def _preset_cfg(preset):
    cfg = copy.deepcopy(settings.DEFAULTS)
    cfg["model"]["preset"] = preset
    return cfg


def _normalize_audio(src):
    """Decode any clip to a 16 kHz mono wav that both engines can read.

    Faster-whisper's decode_audio (PyAV) resamples and down-mixes, so we reuse
    it for the SenseVoice path too, which expects 16k mono. Cached in a tempdir.
    """
    cached = os.path.join(TEMP_DIR, os.path.basename(src) + ".16k.wav")
    if os.path.exists(cached):
        return cached
    try:
        from faster_whisper.audio import decode_audio
        samples = decode_audio(src, sampling_rate=16000)
    except Exception as exc:
        print("  warning: could not decode %r (%s); passing the raw path" % (src, exc))
        return src
    import struct
    ints = (max(-1.0, min(1.0, float(s))) * 32767 for s in samples)
    data = struct.pack("<%dh" % len(samples), *[int(v) for v in ints])
    with open(cached, "wb") as f:
        f.write(b"RIFF")
        f.write(struct.pack("<I", 36 + len(data)))
        f.write(b"WAVEfmt ")
        f.write(struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16))
        f.write(b"data")
        f.write(struct.pack("<I", len(data)))
        f.write(data)
    return cached


import subprocess
import threading


def _nvidia_smi_memory_used():
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        if out.returncode != 0:
            return None
        lines = [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]
        if not lines:
            return None
        return int(lines[0])
    except Exception:
        return None


class _BenchVRAMSampler(threading.Thread):
    def __init__(self, interval=0.1):
        super().__init__(daemon=True)
        self.interval = interval
        self.samples = []
        self._halt = threading.Event()

    def run(self):
        while not self._halt.is_set():
            val = _nvidia_smi_memory_used()
            if val is not None:
                self.samples.append(val)
            self._halt.wait(self.interval)

    def stop(self):
        self._halt.set()
        self.join(timeout=5)
    except Exception:
        return None


class _BenchVRAMSampler(threading.Thread):
    def __init__(self, interval=0.1):
        super().__init__(daemon=True)
        self.interval = interval
        self.samples = []
        self._halt = threading.Event()

    def run(self):
        while not self._halt.is_set():
            val = _nvidia_smi_memory_used()
            if val is not None:
            sampler = _BenchVRAMSampler()
            sampler.start()
            time.sleep(0.3)
            baseline = min(sampler.samples) if sampler.samples else (_nvidia_smi_memory_used() or 0)

            transcriber = Transcriber(model_resolution, log=lambda msg: print("    " + msg))
            t0 = time.time()
            transcript = transcriber.transcribe(audio, _preset_cfg(preset))
            rtf = (time.time() - t0) / seconds if seconds else 0.0
            time.sleep(0.2)
            sampler.stop()

            peak = max(sampler.samples) if sampler.samples else baseline
            vram_diff = max(0, peak - baseline)
            vram_str = "%dMB" % vram_diff if sampler.samples or baseline > 0 else "N/A"

            row = "  %-32s rtf=%.3f vram=%s  %s" % \
                  (label, rtf, vram_str, (transcript.text or "<empty>")[:120])

class _BenchVRAMSampler(threading.Thread):
    def __init__(self, interval=0.1):
        super().__init__(daemon=True)
        self.interval = interval
        self.samples = []
        self._halt = threading.Event()

    def run(self):
        while not self._halt.is_set():
            val = _nvidia_smi_memory_used()
            if val is not None:
            sampler = _BenchVRAMSampler()
            sampler.start()
            time.sleep(0.3)
            baseline = min(sampler.samples) if sampler.samples else (_nvidia_smi_memory_used() or 0)

            transcriber = Transcriber(model_resolution, log=lambda msg: print("    " + msg))
            t0 = time.time()
            transcript = transcriber.transcribe(audio, _preset_cfg(preset))
            rtf = (time.time() - t0) / seconds if seconds else 0.0
            time.sleep(0.2)
            sampler.stop()

            peak = max(sampler.samples) if sampler.samples else baseline
            vram_diff = max(0, peak - baseline)
            vram_str = "%dMB" % vram_diff if sampler.samples or baseline > 0 else "N/A"

            row = "  %-32s rtf=%.3f vram=%s  %s" % \
                  (label, rtf, vram_str, (transcript.text or "<empty>")[:120])
def main():
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clips", default=os.path.join(repo, "bench"),
                        help="folder of wav clips to transcribe (default: repo/bench)")
    parser.add_argument("--presets", default=",".join(_PRESET_ORDER),
                        help="comma-separated preset list to compare")
    parser.add_argument("--out", default=None,
                        help="write a UTF-8 results table to this file "
                             "(avoids console encoding mangling)")
    args = parser.parse_args()

    clips = sorted(glob.glob(os.path.join(args.clips, "*.wav")))
    if not clips:
        print("no .wav clips found in %s — record a few mixed Cantonese+English "
              "samples there first" % args.clips)
        return 2
    presets = [p.strip() for p in args.presets.split(",") if p.strip()]
    for p in presets:
        if p not in model_resolution.PRESETS:
            print("unknown preset: %s (valid: %s)" % (p, ", ".join(_PRESET_ORDER)))
            return 2

    print("presets:", ", ".join(model_resolution.preset_label(p) for p in presets))
    out_lines = ["# presets: " + ", ".join(model_resolution.preset_label(p) for p in presets)]
    for clip in clips:
        audio = _normalize_audio(clip)
        seconds = _audio_seconds(audio)
        print("\n=== %s (%s s) ===" % (os.path.basename(clip), round(seconds, 1)))
        out_lines.append("== %s (%s s) ==" % (os.path.basename(clip), round(seconds, 1)))
        for preset in presets:
            label = model_resolution.preset_label(preset)
            source = model_resolution.PRESETS[preset]["source"]
            if preset.startswith("whisper") and isinstance(source, str) \
                    and os.path.isabs(source):
                label += " [local %s]" % os.path.basename(source)
            sampler = _BenchVRAMSampler()
            sampler.start()
            time.sleep(0.3)
            baseline = min(sampler.samples) if sampler.samples else (_nvidia_smi_memory_used() or 0)

            transcriber = Transcriber(model_resolution, log=lambda msg: print("    " + msg))
            t0 = time.time()
            transcript = transcriber.transcribe(audio, _preset_cfg(preset))
            rtf = (time.time() - t0) / seconds if seconds else 0.0
            time.sleep(0.2)
            sampler.stop()

            peak = max(sampler.samples) if sampler.samples else baseline
            vram_diff = max(0, peak - baseline)
            vram_str = "%dMB" % vram_diff if sampler.samples or baseline > 0 else "N/A"

            row = "  %-32s rtf=%.3f vram=%s  %s" % \
                  (label, rtf, vram_str, (transcript.text or "<empty>")[:120])
            print(row)
            out_lines.append(row)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write("\n".join(out_lines) + "\n")
        print("\nwrote results table: %s" % args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
