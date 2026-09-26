"""Build the portable WhisperTrad folder with PyInstaller --onedir.

Usage (from repo root):
    py -3.10 packaging/build.py

Produces dist/WhisperTrad/ = WhisperTrad.exe + _internal/ (runtime only)
+ settings.json. The nvidia CUDA DLLs and funasr/torch importables are
collected in packaging/WhisperTrad.spec. **No model checkpoints ship in the
bundle**: first-run users download models in-app via Settings → 模型管理
(sensevoice recommended first, then e.g. whisper-large-v2-cantonese). The
build is small and the 模型管理 download page is the only model source.
"""
import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(REPO, "dist")

# the build stamp writer lives at the repo root
sys.path.insert(0, REPO)
import build_stamp  # noqa: E402

# First-run settings: the default preset is sensevoice (the smallest catalog
# model covering zh/yue/en/ja/ko); the user installs it from 模型管理 on
# first launch. No bundled checkpoints exist to reference.
SETTINGS = {
    "recording": {"device": "default", "sample_rate": 16000},
    "hotkey": {"ctrl": True, "alt": False, "shift": False, "win": True, "vk": 91},
    "language": "auto",
    "convert_to_traditional": True,
    "model": {"preset": "sensevoice", "backend": "funasr",
              "size": "small", "device": "cuda", "compute_type": "float16"},
}


def main():
    os.chdir(REPO)
    if os.path.isdir(DIST):
        shutil_rmtree(DIST)
    cmd = [sys.executable, "-m", "PyInstaller",
           "--noconfirm", "--clean",
           "packaging/WhisperTrad.spec"]
    print("running:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=REPO)

    out = os.path.join(DIST, "WhisperTrad")
    if not os.path.isdir(out):
        sys.exit("build failed: %s not produced" % out)

    with open(os.path.join(out, "settings.json"), "w", encoding="utf-8") as f:
        json.dump(SETTINGS, f, ensure_ascii=False, indent=2)
    print("wrote settings.json at", os.path.join(out, "settings.json"))

    stamp = build_stamp.write_stamp(out, repo_dir=REPO)
    print("wrote build stamp:", json.dumps(stamp))

    verify = os.path.join(REPO, "packaging", "verify_bundle.py")
    subprocess.check_call([sys.executable, verify, "--dist-dir", out],
                          cwd=REPO)
    print("verify_bundle: bundle assets OK")

    print("DONE ->", out)
    print("No models ship in the bundle: first run, open Settings → 模型管理")
    print("and install a model (sensevoice recommended). Then dictate.")


def shutil_rmtree(path):
    import shutil
    shutil.rmtree(path, ignore_errors=True)


if __name__ == "__main__":
    main()
