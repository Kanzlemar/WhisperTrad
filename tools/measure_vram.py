# measure_vram.py — measure the peak CUDA VRAM of every 模型目錄 model.
#
# For every catalog model x compute type the tool runs one measurement in a
# fresh subprocess (so no earlier model's CUDA allocations leak into the
# next): it samples `nvidia-smi --query-gpu=memory.used` in a thread, loads
# the model the way the app loads it, transcribes one bench clip, and reports
#   peak_mib = highest memory.used during load + dictation
#              - lowest memory.used before loading (the baseline)
# The numbers feed model_manager.VRAM_PEAKS_MIB (最低 = peak; 建議 = peak + 1 GB).
#
# Sources follow the 模型目錄: CT2 repos are loaded by repo id; fine-tunes
# marked convert=True use the converted checkpoint under the models dir.
# --source ID=PATH overrides one (e.g. a full-precision conversion in a temp
# dir that is not installed yet).
#
# Usage (repo venv, Windows + NVIDIA GPU):
#   .venv\Scripts\python.exe tools/measure_vram.py
#   ... --models whisper-base,sensevoice --compute-types float16
#   ... --out .scratch/gpu-analysis/vram-measurements.json
#
# SenseVoice is measured once (float16): the app's funasr loader hardcodes
# device="cuda", dtype="float16" and ignores model.compute_type.
import argparse
import datetime
import json
import os
import subprocess
import sys
import threading
import time
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import model_manager  # noqa: E402
import model_resolution  # noqa: E402
import paths  # noqa: E402

DEFAULT_TYPES = ("float16", "int8_float16")
MARKER = "MEASURE_JSON:"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def _nvidia_smi(query, timeout=5):
    out = subprocess.run(
        ["nvidia-smi", "--query-gpu=" + query,
         "--format=csv,noheader,nounits"],
        capture_output=True, text=True, timeout=timeout)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or "nvidia-smi failed")
    lines = [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]
    if not lines:
        raise RuntimeError("nvidia-smi returned no rows")
    return lines


def _memory_used_mib():
    return int(_nvidia_smi("memory.used")[0])


class _Sampler(threading.Thread):
    """Poll nvidia-smi memory.used until stopped; keep every sample."""

    def __init__(self, interval=0.1):
        super().__init__(daemon=True)
        self.interval = interval
        self.samples = []
        self._halt = threading.Event()

    def run(self):
        while not self._halt.is_set():
            try:
                self.samples.append(_memory_used_mib())
            except Exception:
                pass
            self._halt.wait(self.interval)

    def stop(self):
        self._halt.set()
        self.join(timeout=10)


def _clip_seconds(path):
    with wave.open(path, "rb") as w:
        return w.getnframes() / float(w.getframerate() or 1)


def default_clip(repo):
    bench = os.path.join(repo, "bench")
    clips = [os.path.join(bench, f) for f in os.listdir(bench)
             if f.lower().endswith(".wav")]
    if not clips:
        raise SystemExit("no bench/*.wav clip found — pass --clip")
    return max(clips, key=_clip_seconds)


def catalog_source(model_id):
    """The checkpoint a 模型庫 install would load for this catalog id."""
    entry = model_manager.CATALOG[model_id]
    if entry.get("convert"):
        return os.path.join(paths.user_models_dir(), model_id)
    return entry["repo"]


def _add_cuda_dirs():
    """The app prepends the bundled cuBLAS/cuDNN dirs before importing CT2."""
    from transcriber import nvidia_bin_dirs
    for d in nvidia_bin_dirs():
        if os.path.isdir(d):
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")


def _run_sensevoice(clip, source=None):
    from funasr import AutoModel
    if source and os.path.isdir(source):
        model = AutoModel(model=source, disable_update=True,
                          device="cuda", dtype="float16")
        return _sensevoice_text(model, clip), source
    local = os.path.join(paths.user_models_dir(), "sensevoice")
    if os.path.isdir(local):
        model = AutoModel(model=local, disable_update=True,
                          device="cuda", dtype="float16")
        return _sensevoice_text(model, clip), local
    model = AutoModel(model="iic/SenseVoiceSmall", trust_remote_code=True,
                      device="cuda", dtype="float16", disable_update=True)
    return _sensevoice_text(model, clip), "iic/SenseVoiceSmall"


def _sensevoice_text(model, clip):
    res = model.generate(input=clip, language="auto", use_itn=True)
    return (res[0].get("text") if res else "") or ""


def _run_whisper(source, compute_type, clip):
    _add_cuda_dirs()
    from faster_whisper import WhisperModel
    model = WhisperModel(source, device="cuda", compute_type=compute_type)
    try:
        segments, _info = model.transcribe(clip, vad_filter=True)
        return "".join(s.text for s in segments)
    except IndexError:
        # The app retries the Cantonese fine-tunes with language="zh" when
        # auto-detection has no language tokens (transcriber.py's
        # _no_lang_detect path). Mirror it so the measurement matches a real
        # dictation.
        segments, _info = model.transcribe(
            clip, vad_filter=True, language="zh")
        return "".join(s.text for s in segments)


def _worker(args):
    """One model x compute type, in its own process. Prints a JSON line."""
    model_id = args.worker[0]
    compute_type = args.worker[1]
    source = dict(args.source or []).get(model_id) or catalog_source(model_id)
    engine = model_resolution.engine_of(model_id)

    sampler = _Sampler()
    sampler.start()
    time.sleep(0.8)
    baseline = min(sampler.samples) if sampler.samples else _memory_used_mib()
    t0 = time.time()
    if engine == "funasr":
        text, source = _run_sensevoice(args.clip, source=dict(args.source or []).get(model_id))
    else:
        text = _run_whisper(source, compute_type, args.clip)
    seconds = time.time() - t0
    time.sleep(0.5)
    sampler.stop()
    peak_used = max(sampler.samples) if sampler.samples else baseline
    payload = {
        "model": model_id,
        "compute_type": compute_type,
        "source": source,
        "baseline_mib": baseline,
        "peak_used_mib": peak_used,
        "peak_mib": peak_used - baseline,
        "seconds": round(seconds, 1),
        "samples": len(sampler.samples),
        "text_chars": len(text or ""),
    }
    print(MARKER + json.dumps(payload, ensure_ascii=False))
    return 0


def _parse_source(values):
    pairs = []
    for v in values or []:
        if "=" not in v:
            raise SystemExit("--source expects ID=PATH: %r" % v)
        pairs.append(tuple(v.split("=", 1)))
    return pairs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", default=",".join(model_manager.CATALOG),
                        help="comma-separated catalog ids (default: all)")
    parser.add_argument("--compute-types", default=",".join(DEFAULT_TYPES))
    parser.add_argument("--clip", default=None,
                        help="wav clip to transcribe (default: longest in bench/)")
    parser.add_argument("--source", action="append", default=[],
                        metavar="ID=PATH", help="override the checkpoint for a model")
    parser.add_argument("--out", default=None, help="write the JSON result here")
    parser.add_argument("--merge", action="store_true",
                        help="merge into an existing --out file (replace the "
                             "measured model x compute_type pairs)")
    parser.add_argument("--worker", nargs=2, metavar=("MODEL", "COMPUTE_TYPE"),
                        help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    args.clip = args.clip or default_clip(repo)
    args.source = _parse_source(args.source)

    if args.worker:
        return _worker(args)

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    types = [t.strip() for t in args.compute_types.split(",") if t.strip()]
    for m in models:
        if m not in model_manager.CATALOG:
            raise SystemExit("unknown catalog model: %s" % m)

    gpu = _nvidia_smi("name")[0]
    total_mib = int(_nvidia_smi("memory.total")[0])
    driver = _nvidia_smi("driver_version")[0]
    try:
        import ctranslate2
        ct2_version = ctranslate2.__version__
    except Exception:
        ct2_version = ""

    results = []
    for model_id in models:
        engine = model_resolution.engine_of(model_id)
        model_types = ["float16"] if engine == "funasr" else types
        for compute_type in model_types:
            print("measuring %-26s %-13s ..." % (model_id, compute_type),
                  flush=True)
            cmd = [sys.executable, os.path.abspath(__file__),
                   "--worker", model_id, compute_type, "--clip", args.clip]
            for pair in args.source:
                cmd += ["--source", "%s=%s" % pair]
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")
            payload = None
            for line in proc.stdout.splitlines():
                if line.startswith(MARKER):
                    payload = json.loads(line[len(MARKER):])
            if payload is None:
                print("  FAILED (exit %s)" % proc.returncode)
                tail = (proc.stderr or "").strip().splitlines()[-8:]
                for ln in tail:
                    print("   ", ln)
                results.append({"model": model_id, "compute_type": compute_type,
                                "error": " | ".join(tail)[-800:]})
                continue
            print("  peak %s MiB  (baseline %s, used %s, %.1fs, %d chars)"
                  % (payload["peak_mib"], payload["baseline_mib"],
                     payload["peak_used_mib"], payload["seconds"],
                     payload["text_chars"]), flush=True)
            results.append(payload)

    try:
        clip_label = os.path.relpath(args.clip, repo)
    except ValueError:
        clip_label = os.path.abspath(args.clip)
    doc = {
        "gpu": gpu,
        "total_mib": total_mib,
        "driver": driver,
        "ctranslate2": ct2_version,
        "measured_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "clip": clip_label,
        "clip_seconds": round(_clip_seconds(args.clip), 1),
        "results": results,
    }
    if args.out and args.merge and os.path.isfile(args.out):
        try:
            with open(args.out, encoding="utf-8") as f:
                old = json.load(f)
            new_keys = {(r.get("model"), r.get("compute_type"))
                        for r in results}
            kept = [r for r in old.get("results", [])
                    if (r.get("model"), r.get("compute_type")) not in new_keys]
            doc["results"] = kept + results
            order = {m: i for i, m in enumerate(model_manager.CATALOG)}
            doc["results"].sort(key=lambda r: (
                order.get(r.get("model"), 99),
                0 if r.get("compute_type") == "float16" else 1))
            doc["gpu"] = old.get("gpu", doc["gpu"])
            doc["total_mib"] = old.get("total_mib", doc["total_mib"])
            doc["driver"] = old.get("driver", doc["driver"])
            doc["ctranslate2"] = old.get("ctranslate2", doc["ctranslate2"])
        except Exception as exc:
            print("could not merge %s: %s" % (args.out, exc))
    text = json.dumps(doc, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("\nwrote", args.out)
    print("\n=== VRAM_PEAKS_MIB ===")
    print("VRAM_PEAKS_MIB = {")
    for r in doc["results"]:
        if "peak_mib" in r:
            print('    ("%s", "%s"): %d,'
                  % (r["model"], r["compute_type"], r["peak_mib"]))
    print("}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
