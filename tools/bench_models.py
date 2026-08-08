# bench_models.py — A/B comparison of WhisperTrad presets over a folder of
# user-recorded clips. Outputs, per clip x preset: transcription text, RTF
# (inference seconds / audio seconds) and approx CUDA VRAM.
#
# Run under Python 3.10, e.g.:
#   <py310> tools/bench_models.py --clips bench --presets whisper-small-cantonese,sensevoice
#
# Model weights are never re-downloaded: whisper presets reuse the HF cache or
# the `.models/` conversions; SenseVoice reuses the ModelScope cache.
import argparse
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
import settings  # noqa: E402

_PRESET_ORDER = settings.PRESET_OPTIONS

TEMP_DIR = tempfile.mkdtemp(prefix="whispertrad-bench-")


def _audio_seconds(path):
    try:
        with wave.open(path, "rb") as w:
            return w.getnframes() / float(w.getframerate())
    except Exception:
        return 0.0


def _engines(preset):
    info = settings.PRESETS[preset]
    if info["engine"] == "funasr":
        return "funasr", None
    return "whisper", info["source"]


def _new_engine(preset):
    engine, source = _engines(preset)
    if engine == "funasr":
        from funasr import AutoModel
        return AutoModel(model="iic/SenseVoiceSmall", trust_remote_code=True,
                         device="cuda", dtype="float16", disable_update=True), source
    from faster_whisper import WhisperModel
    if isinstance(source, str) and os.path.isabs(source) and not os.path.isdir(source):
        print("  CT2 weights missing at %s, falling back to small" % source)
        source = "small"
    return WhisperModel(source, device="cuda", compute_type="float16"), source


def _run(model, engine, clip, seconds):
    t0 = time.time()
    if engine == "funasr":
        res = model.generate(input=clip, language="auto", use_itn=True)
        raw = res[0]["text"] if res and res[0].get("text") else ""
        import re
        text = re.sub(r"<\|[^|]+\|>", "", raw).replace("\ufeff", "").strip()
    else:
        try:
            segs, _ = model.transcribe(clip, vad_filter=True)
        except IndexError:
            # Some Cantonese fine-tunes have no standard language tokens, so
            # auto-detection yields an empty list; force zh to keep the run going.
            segs, _ = model.transcribe(clip, vad_filter=True, language="zh")
        text = "".join(s.text for s in segs).strip()
    rtf = (time.time() - t0) / seconds if seconds else 0.0
    return text, rtf


def _reset_peak_vram():
    try:
        import torch
        torch.cuda.reset_peak_memory_stats()
    except Exception:
        pass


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


def _vram_mb():
    try:
        import torch
        return round(torch.cuda.max_memory_allocated() / 1048576)
    except Exception:
        return 0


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
        if p not in settings.PRESETS:
            print("unknown preset: %s (valid: %s)" % (p, ", ".join(_PRESET_ORDER)))
            return 2

    print("presets:", ", ".join(settings.preset_label(p) for p in presets))
    out_lines = ["# presets: " + ", ".join(settings.preset_label(p) for p in presets)]
    for clip in clips:
        audio = _normalize_audio(clip)
        print("\n=== %s (%s s) ===" % (os.path.basename(clip),
                                       round(_audio_seconds(audio), 1)))
        out_lines.append("== %s (%s s) ==" % (os.path.basename(clip),
                                              round(_audio_seconds(audio), 1)))
        for preset in presets:
            engine, _ = _engines(preset)
            model, source = _new_engine(preset)
            label = settings.preset_label(preset)
            if preset.startswith("whisper"):
                label += (" [local %s]" % os.path.basename(source)
                          if os.path.isabs(source) else "")
            _reset_peak_vram()
            text, rtf = _run(model, engine, audio, _audio_seconds(audio))
            row = "  %-32s rtf=%.3f vram=%dMB  %s" % \
                  (label, rtf, _vram_mb(), (text or "<empty>")[:120])
            print(row)
            out_lines.append(row)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write("\n".join(out_lines) + "\n")
        print("\nwrote results table: %s" % args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())