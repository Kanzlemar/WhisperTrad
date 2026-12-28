"""Verify a built dist/WhisperTrad bundle contains every runtime asset the
frozen app needs. Exit 0 when the bundle is complete, 1 otherwise.

This is the regression guard for packaging bugs where PyInstaller silently
omits something the frozen app needs at runtime:

- **Data files** (resolved from disk, e.g. faster-whisper's silero VAD .onnx,
  loaded at transcribe time) must exist under ``_internal/...``.
- **Pure-Python modules** land inside the embedded ``PYZ.pyz`` archive, not as
  loose files -- e.g. pystray + PIL. If they drift out, the tray icon (the
  only entry point to the Settings UI) silently no-ops.
- **No model checkpoints** may ship in the bundle: the app has no bundled
  models; users install them in-app via Settings → 模型管理. A stray
  checkpoint under ``_internal/model`` means the packager re-bundled GBs the
  download page is supposed to deliver.

Usage:
    py -3.10 packaging/verify_bundle.py [--dist dist/WhisperTrad]
"""
import argparse
import os
import subprocess
import sys

DATA_FILES = {
    "faster_whisper/assets/silero_vad_v6.onnx": "faster-whisper VAD",
    "assets/whispertrad.ico": "app icon",
}

# Modules the frozen app imports at runtime. These live inside PYZ.pyz
# (embedded in WhisperTrad.exe), so they cannot be checked as files.
PYZ_MODULES = (
    "app_icon",         # renders tray state icons; regenerates whispertrad.ico
    "faster_whisper",
    "pystray",          # tray icon; its Settings menu is the only settings entry
    "pystray._win32",
    "PIL",              # Pillow, for the tray icon image
    "PIL.Image",
    "PIL.ImageDraw",
)


def check_pyz(exe_path):
    """Return module names in PYZ.pyz embedded in the frozen exe."""
    from PyInstaller.archive.readers import CArchiveReader
    archive = CArchiveReader(exe_path)
    pyz = archive.open_embedded_archive("PYZ.pyz")
    return set(pyz.toc.keys())


def check_integrity_label(exe_path, runner=None):
    """Return (ok, detail) for the exe's Windows mandatory integrity label.

    A Low/Untrusted label (inherited from a sandboxed repo) makes UIPI block
    the tray icon and the Ctrl+Win low-level keyboard hook at runtime.
    """
    if sys.platform != "win32" and runner is None:
        return (True, "skipped (non-win32)")
    if runner is None:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        def runner(path):
            return subprocess.run(
                ["icacls", path], capture_output=True, text=True, timeout=5,
                encoding="utf-8", errors="replace",
                creationflags=creationflags)

    try:
        result = runner(exe_path)
    except Exception as e:
        return (False, "icacls failed: %r" % (e,))
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        return (False, "icacls failed: %s" % (detail or "exit %d" % result.returncode))
    output = (result.stdout or "").lower()
    if ("low mandatory level" in output
            or "untrusted mandatory level" in output):
        return (
            False,
            "LOW INTEGRITY LABEL on %s — UIPI will block tray icon and "
            "Ctrl+Win hotkey; copy bundle outside sandboxed repo or reset "
            "integrity label to Medium in an elevated prompt" % exe_path)
    return (True, "integrity OK")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist-dir", default=None,
                    help="bundle folder (default: repo dist/WhisperTrad)")
    args = ap.parse_args()
    if args.dist_dir:
        bundle = args.dist_dir
    else:
        bundle = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "dist", "WhisperTrad")
    internal = os.path.join(bundle, "_internal")

    failures = []

    for rel, label in DATA_FILES.items():
        path = os.path.join(internal, rel)
        if not os.path.isfile(path):
            failures.append("MISSING %s (%s): %s" % (rel, label, path))
            continue
        if os.path.getsize(path) == 0:
            failures.append("EMPTY %s (%s): %s" % (rel, label, path))
            continue
        if rel.endswith(".onnx"):
            try:
                import onnxruntime as ort
                ort.InferenceSession(path, providers=["CPUExecutionProvider"])
            except Exception as e:
                failures.append("UNLOADABLE %s (%s): %r" % (rel, label, e))
                continue
        print("ok   %s" % rel)

    exe = os.path.join(bundle, "WhisperTrad.exe")
    if os.path.isfile(exe):
        try:
            modules = check_pyz(exe)
            for name in PYZ_MODULES:
                if name in modules:
                    print("ok   %s (pyz)" % name)
                else:
                    failures.append("MISSING module %s (not in PYZ.pyz)" % name)
        except Exception as e:
            failures.append("cannot inspect PYZ: %r" % (e,))
        ok, detail = check_integrity_label(exe)
        if not ok:
            failures.append(detail)
        else:
            print("ok   integrity level (%s)" % detail)

    # The bundle must carry NO model checkpoints: the 模型管理 download page
    # is the only model source. A checkpoint under _internal/model means the
    # packager silently re-bundled GBs (regression guard).
    model_dir = os.path.join(internal, "model")
    if os.path.isdir(model_dir):
        strays = os.listdir(model_dir)
        if strays:
            failures.append(
                "BUNDLED MODELS found under _internal/model: %s -- the "
                "app downloads models in-app; remove them from the build"
                % ", ".join(strays))
        else:
            print("ok   _internal/model empty (no bundled models)")
    else:
        print("ok   no _internal/model dir (no bundled models)")

    if failures:
        print("FAIL: %d missing/empty/unloadable bundle asset(s)" % len(failures))
        for f in failures:
            print("  " + f)
        raise SystemExit(1)
    print("bundle assets OK")


if __name__ == "__main__":
    main()
