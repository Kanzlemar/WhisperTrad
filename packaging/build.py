"""Build the portable WhisperTrad folder with PyInstaller --onedir.

Usage (from repo root):
    py -3.10 packaging/build.py

Produces dist/WhisperTrad/ = WhisperTrad.exe + _internal/ (runtime + models)
+ settings.json. The nvidia CUDA DLLs and funasr/torch importables are
collected in packaging/WhisperTrad.spec; the three bundled checkpoints and the
normalised settings.json are laid down afterwards.
"""
import json
import os
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(REPO, "dist")
MODELS_SRC = os.path.join(REPO, ".models")
INPUT_SENSEVOICE = os.path.join(REPO, "packaging", "inputs", "sensevoice")
BUNDLED_MODELS = ("whisper-large-v2-cantonese", "whisper-small-cantonese")

# the build stamp writer lives at the repo root
sys.path.insert(0, REPO)
import build_stamp  # noqa: E402

SETTINGS = {
    "recording": {"device": "default", "sample_rate": 16000},
    "hotkey": {"ctrl": True, "alt": False, "shift": False, "win": True, "vk": 91},
    "language": "auto",
    "convert_to_traditional": True,
    "model": {"preset": "whisper-large-v2-cantonese", "backend": "whisper",
              "size": "small", "device": "cuda", "compute_type": "float16"},
}


def _copy_models(out_dir):
    model_dir = os.path.join(out_dir, "_internal", "model")
    os.makedirs(model_dir, exist_ok=True)
    for name in BUNDLED_MODELS:
        src = os.path.join(MODELS_SRC, name)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(model_dir, name))
            print("  model:", name)
        else:
            print("WARNING: missing bundled model %s (skipped)" % src)
    sense = os.path.join(model_dir, "sensevoice")
    if os.path.isdir(INPUT_SENSEVOICE):
        shutil.copytree(INPUT_SENSEVOICE, sense)
        print("  model: sensevoice")
    else:
        sys.exit("FATAL: no packaging/inputs/sensevoice snapshot; the bundled "
                 "app never downloads models (SPEC-portable-exe.md). Copy the "
                 "iic/SenseVoiceSmall checkpoint there before building.")


def main():
    os.chdir(REPO)
    if os.path.isdir(DIST):
        shutil.rmtree(DIST)
    cmd = [sys.executable, "-m", "PyInstaller",
           "--noconfirm", "--clean",
           "packaging/WhisperTrad.spec"]
    print("running:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=REPO)

    out = os.path.join(DIST, "WhisperTrad")
    if not os.path.isdir(out):
        sys.exit("build failed: %s not produced" % out)

    _copy_models(out)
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
    print("Manual verify: double-click WhisperTrad.exe, pick sensevoice preset,")
    print("dictate, confirm bilingual output comes from the right engine.")


if __name__ == "__main__":
    main()