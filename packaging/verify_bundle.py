"""Verify a built dist/WhisperTrad bundle contains every runtime asset the
frozen app needs. Exit 0 when the bundle is complete, 1 otherwise.

This is the regression guard for packaging bugs where PyInstaller silently
omits something the frozen app needs at runtime:

- **Data files** (resolved from disk, e.g. faster-whisper's silero VAD .onnx,
  loaded at transcribe time) must exist under ``_internal/...``.
- **Pure-Python modules** land inside the embedded ``PYZ.pyz`` archive, not as
  loose files -- e.g. pystray + PIL. If they drift out, the tray icon (the
  only entry point to the Settings UI) silently no-ops.

Usage:
    py -3.10 packaging/verify_bundle.py [--dist dist/WhisperTrad]
"""
import argparse
import os
import sys

DATA_FILES = {
    "faster_whisper/assets/silero_vad_v6.onnx": "faster-whisper VAD",
}

# Modules the frozen app imports at runtime. These live inside PYZ.pyz
# (embedded in WhisperTrad.exe), so they cannot be checked as files.
PYZ_MODULES = (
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

    if failures:
        print("FAIL: %d missing/empty/unloadable bundle asset(s)" % len(failures))
        for f in failures:
            print("  " + f)
        raise SystemExit(1)
    print("bundle assets OK")


if __name__ == "__main__":
    main()