"""Build the portable WhisperTrad folder with PyInstaller --onedir.

Usage (from repo root):
    py -3.10 packaging/build.py
    py -3.10 packaging/build.py --distpath C:\\build\\WhisperTrad
    py -3.10 packaging/build.py --distpath C:\\build\\WhisperTrad --preserve-user-data
    py -3.10 packaging/build.py --distpath C:\\build\\WhisperTrad --zip C:\\build\\WhisperTrad.zip

Produces dist/WhisperTrad/ = WhisperTrad.exe + _internal/ (runtime only)
+ settings.json. The nvidia CUDA DLLs and funasr/torch importables are
collected in packaging/WhisperTrad.spec. **No model checkpoints ship in the
bundle**: first-run users download models in-app via Settings → 模型管理
(sensevoice recommended first, then e.g. whisper-large-v2-cantonese). The
build is small and the 模型管理 download page is the only model source.

Use --distpath to build outside the repo. A repo carrying a sandbox Low
Mandatory Level ACL would otherwise stamp that label onto the exe and trigger
Windows UIPI blocks (caught by packaging/verify_bundle.py).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Writable user data beside the exe that --preserve-user-data carries across
# a rebuild. Only these entries are touched; distpath itself is never deleted.
USER_DATA_ENTRIES = ("models", "settings.json", "app.log")
_TMP_ICON_RE = re.compile(r"^tmp.*\.ico$", re.IGNORECASE)
_REQUIRED_ZIP_ENTRIES = (
    "WhisperTrad/WhisperTrad.exe",
    "WhisperTrad/settings.json",
    "WhisperTrad/build.json",
)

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
    "general": {"start_at_login": False, "onboarding_completed": False},
    "model": {"preset": "sensevoice", "backend": "funasr",
              "size": "small", "device": "cuda", "compute_type": "auto"},
}


def zip_bundle(bundle_dir, zip_path, compresslevel=1):
    """Write a clean distributable ZIP of ``bundle_dir`` and verify it."""
    zip_path = os.path.abspath(zip_path)
    os.makedirs(os.path.dirname(zip_path), exist_ok=True)
    for forbidden in ("models", "app.log"):
        if os.path.exists(os.path.join(bundle_dir, forbidden)):
            raise SystemExit(
                "refusing to zip %s: user data entry %r exists in bundle "
                "(build a clean release folder)" % (bundle_dir, forbidden))

    file_count = 0
    with zipfile.ZipFile(
            zip_path, "w", compression=zipfile.ZIP_DEFLATED,
            allowZip64=True, compresslevel=compresslevel) as zf:
        for root, dirs, files in os.walk(bundle_dir):
            dirs.sort()
            for filename in sorted(files):
                if _TMP_ICON_RE.match(filename):
                    continue
                full_path = os.path.join(root, filename)
                relpath = os.path.relpath(full_path, bundle_dir)
                arcname = "WhisperTrad/" + relpath.replace(os.sep, "/")
                zf.write(full_path, arcname)
                file_count += 1

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
    missing = [name for name in _REQUIRED_ZIP_ENTRIES if name not in names]
    if missing:
        try:
            os.remove(zip_path)
        except OSError:
            pass
        raise SystemExit(
            "zip verification failed: missing required entries: %s"
            % ", ".join(missing))
    return file_count, os.path.getsize(zip_path)


def main(argv=None, runner=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--distpath", default=os.path.join(REPO, "dist"),
        help="output parent directory for WhisperTrad/ "
             "(default: %(default)s)")
    parser.add_argument(
        "--workpath", default=None,
        help="optional PyInstaller --workpath directory")
    parser.add_argument(
        "--preserve-user-data", action="store_true",
        help="keep models/, settings.json and app.log from an existing "
             "<distpath>/WhisperTrad across the rebuild")
    parser.add_argument(
        "--zip", default=None, metavar="PATH",
        help="also write a distributable ZIP archive of the verified bundle")
    parser.add_argument(
        "--compresslevel", type=int, default=1, choices=range(0, 10),
        metavar="0..9",
        help="ZIP deflate compression level 0-9 (default: %(default)s)")
    args = parser.parse_args(argv)

    if args.zip and args.preserve_user_data:
        parser.error(
            "--zip cannot be combined with --preserve-user-data "
            "(build a clean release folder)")

    distpath = os.path.abspath(args.distpath)
    workpath = os.path.abspath(args.workpath) if args.workpath else None
    if runner is None:
        runner = subprocess.check_call

    os.makedirs(distpath, exist_ok=True)
    out = os.path.join(distpath, "WhisperTrad")

    backup_dir = None
    preserved = []
    if args.preserve_user_data and os.path.isdir(out):
        backup_dir = tempfile.mkdtemp(
            prefix=".whispertrad-backup-", dir=distpath)
        for name in USER_DATA_ENTRIES:
            src = os.path.join(out, name)
            if os.path.exists(src):
                shutil.move(src, os.path.join(backup_dir, name))
                preserved.append(name)

    try:
        # NEVER delete distpath itself: only the build output folder. Users
        # may keep sibling files or other builds next to it.
        if os.path.isdir(out):
            shutil_rmtree(out)
        cmd = [sys.executable, "-m", "PyInstaller",
               "--noconfirm", "--clean",
               "--distpath", distpath]
        if workpath:
            cmd += ["--workpath", workpath]
        cmd.append("packaging/WhisperTrad.spec")
        print("running:", " ".join(cmd))
        runner(cmd, cwd=REPO)

        if not os.path.isdir(out):
            sys.exit("build failed: %s not produced" % out)

        if "settings.json" not in preserved:
            with open(os.path.join(out, "settings.json"), "w",
                      encoding="utf-8") as f:
                json.dump(SETTINGS, f, ensure_ascii=False, indent=2)
            print("wrote settings.json at", os.path.join(out, "settings.json"))

        stamp = build_stamp.write_stamp(out, repo_dir=REPO)
        print("wrote build stamp:", json.dumps(stamp))

        verify = os.path.join(REPO, "packaging", "verify_bundle.py")
        runner([sys.executable, verify, "--dist-dir", out], cwd=REPO)
        print("verify_bundle: bundle assets OK")

        if args.zip:
            file_count, size_bytes = zip_bundle(
                out, args.zip, compresslevel=args.compresslevel)
            print("zip: %d files, %.1f MB -> %s" % (
                file_count, size_bytes / (1024.0 * 1024.0),
                os.path.abspath(args.zip)))

        print("DONE ->", out)
        print("No models ship in the bundle: first run, open Settings → 模型管理")
        print("and install a model (sensevoice recommended). Then dictate.")
    finally:
        if backup_dir:
            if not os.path.isdir(out):
                os.makedirs(out, exist_ok=True)
            for name in preserved:
                shutil.move(
                    os.path.join(backup_dir, name),
                    os.path.join(out, name))
            shutil.rmtree(backup_dir, ignore_errors=True)


def shutil_rmtree(path):
    shutil.rmtree(path, ignore_errors=True)


if __name__ == "__main__":
    main()
