"""Build the Slim WhisperTrad folder (PyInstaller --onedir launcher + uv.exe).

Usage (from repo root):
    py -3.10 packaging/build_slim.py --uv-exe C:\\tools\\uv.exe
    py -3.10 packaging/build_slim.py --distpath D:\\build --zip D:\\build\\WhisperTrad-v1.0.0-win64-slim.zip

Produces <distpath>/WhisperTrad/ with:
    WhisperTrad.exe, _internal/, uv.exe, requirements/requirements-*.txt,
    app/*.py (including runtime_deps.py), app/assets/whispertrad.ico,
    settings.json, build.json

No AI runtime packages or models ship in the bundle: first launch installs
the lightweight core runtime into runtime/ via uv (packaging/slim_runtime.py);
per-engine profiles are installed later from the onboarding flow.
"""
import argparse
import copy
import importlib.util
import inspect
import json
import os
import shutil
import subprocess
import sys
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGING_DIR = os.path.dirname(os.path.abspath(__file__))

for _path in (REPO, PACKAGING_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import build_stamp  # noqa: E402
import runtime_deps  # noqa: E402
import verify_bundle  # noqa: E402


def _load_full_build():
    spec = importlib.util.spec_from_file_location(
        "whispertrad_packaging_build",
        os.path.join(PACKAGING_DIR, "build.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_full_build = _load_full_build()
SETTINGS = _full_build.SETTINGS

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

REQUIRED_FILES = (
    "WhisperTrad.exe",
    "uv.exe",
    "settings.json",
    "build.json",
    os.path.join("app", "whispertrad.py"),
    os.path.join("app", "settings_gui.py"),
    os.path.join("app", "runtime_deps.py"),
    os.path.join("app", "assets", "whispertrad.ico"),
) + tuple(
    os.path.join("requirements", "requirements-%s.txt" % profile)
    for profile in runtime_deps.PROFILES
)

FORBIDDEN_INTERNAL_DIRS = (
    "torch",
    "nvidia",
    "funasr",
    "faster_whisper",
    "ctranslate2",
    "transformers",
    "scipy",
    "llvmlite",
    "model",
)

FORBIDDEN_APP_ENTRIES = ("settings.json", "app.log", ".models")


class SlimBundleError(AssertionError, RuntimeError):
    """Raised when a Slim bundle fails its self-check."""


def verify_slim_bundle(bundle_dir):
    """Assert the Slim bundle has every required file and no heavy packages."""
    bundle_dir = os.path.abspath(bundle_dir)

    missing = [
        rel for rel in REQUIRED_FILES
        if not os.path.isfile(os.path.join(bundle_dir, rel))
    ]
    if missing:
        raise SlimBundleError(
            "slim bundle missing required file(s): %s" % ", ".join(missing))

    app_dir = os.path.join(bundle_dir, "app")
    for root, dirs, files in os.walk(app_dir):
        for dirname in dirs:
            if dirname.lower() == ".models":
                rel = os.path.relpath(os.path.join(root, dirname), bundle_dir)
                raise SlimBundleError(
                    "forbidden entry in app/: %s" % rel)
        for filename in files:
            rel = os.path.relpath(os.path.join(root, filename), bundle_dir)
            if filename.startswith("test_") and filename.endswith(".py"):
                raise SlimBundleError(
                    "test file must not ship in app/: %s" % rel)
            if filename.lower() in FORBIDDEN_APP_ENTRIES:
                raise SlimBundleError(
                    "forbidden entry in app/: %s" % rel)

    internal_dir = os.path.join(bundle_dir, "_internal")
    forbidden = {name.lower() for name in FORBIDDEN_INTERNAL_DIRS}
    if os.path.isdir(internal_dir):
        for root, dirs, _files in os.walk(internal_dir):
            for dirname in dirs:
                if dirname.lower() in forbidden:
                    rel = os.path.relpath(
                        os.path.join(root, dirname), bundle_dir)
                    raise SlimBundleError(
                        "forbidden heavy package dir in _internal: %s" % rel)

    exe_path = os.path.join(bundle_dir, "WhisperTrad.exe")
    ok, detail = verify_bundle.check_integrity_label(exe_path)
    if not ok:
        raise SlimBundleError(
            "WhisperTrad.exe integrity check failed: %s" % detail)
    return True


def _copy_app_sources(repo_dir, app_dir):
    os.makedirs(app_dir, exist_ok=True)
    for name in sorted(os.listdir(repo_dir)):
        if not name.endswith(".py") or name.startswith("test_"):
            continue
        src = os.path.join(repo_dir, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(app_dir, name))


def _write_settings(out_dir):
    settings = copy.deepcopy(SETTINGS)
    settings.setdefault("general", {})["onboarding_completed"] = False
    settings_path = os.path.join(out_dir, "settings.json")
    with open(settings_path, "w", encoding="utf-8") as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)
    return settings_path


def _run_pyinstaller(cmd, runner=None):
    kwargs = {
        "cwd": REPO,
        "creationflags": CREATE_NO_WINDOW,
        "check": True,
    }
    if runner is None:
        subprocess.run(cmd, **kwargs)
        return
    try:
        params = inspect.signature(runner).parameters
    except (TypeError, ValueError):
        runner(cmd, **kwargs)
        return
    if any(p.kind == inspect.Parameter.VAR_KEYWORD
           for p in params.values()):
        runner(cmd, **kwargs)
    else:
        runner(cmd, **{k: v for k, v in kwargs.items() if k in params})


def zip_slim_bundle(bundle_dir, zip_path, compresslevel=6):
    """Write a ZIP64 archive with WhisperTrad/ prefix and verify entries."""
    bundle_dir = os.path.abspath(bundle_dir)
    zip_path = os.path.abspath(zip_path)
    os.makedirs(os.path.dirname(zip_path), exist_ok=True)

    file_count = 0
    skip_dirs = {"runtime", "models", ".models"}
    with zipfile.ZipFile(
            zip_path, "w", compression=zipfile.ZIP_DEFLATED,
            allowZip64=True, compresslevel=compresslevel) as zf:
        for root, dirs, files in os.walk(bundle_dir):
            dirs[:] = sorted(d for d in dirs if d not in skip_dirs)
            for filename in sorted(files):
                if filename == "app.log":
                    continue
                full_path = os.path.join(root, filename)
                relpath = os.path.relpath(full_path, bundle_dir)
                arcname = "WhisperTrad/" + relpath.replace(os.sep, "/")
                zf.write(full_path, arcname)
                file_count += 1

    required_entries = [
        "WhisperTrad/" + rel.replace(os.sep, "/")
        for rel in REQUIRED_FILES
    ]
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
    missing = [name for name in required_entries if name not in names]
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
        help="output parent directory for WhisperTrad/ (default: %(default)s)")
    parser.add_argument(
        "--workpath", default=None,
        help="optional PyInstaller --workpath directory")
    parser.add_argument(
        "--uv-exe", default=None,
        help="path to uv.exe (default: shutil.which('uv'))")
    parser.add_argument(
        "--zip", default=None, metavar="PATH",
        help="also write a ZIP64 distributable archive of the verified bundle")
    parser.add_argument(
        "--compresslevel", type=int, default=6, choices=range(0, 10),
        metavar="0..9",
        help="ZIP deflate compression level 0-9 (default: %(default)s)")
    args = parser.parse_args(argv)

    uv_exe = args.uv_exe or shutil.which("uv")
    if not uv_exe or not os.path.isfile(uv_exe):
        raise SystemExit(
            "uv.exe not found: %s (install uv or pass --uv-exe)"
            % (uv_exe or "uv"))

    profile_files = []
    for profile in runtime_deps.PROFILES:
        src = os.path.join(
            REPO, "packaging", "requirements-%s.txt" % profile)
        if not os.path.isfile(src):
            raise SystemExit("missing profile requirements: %s" % src)
        profile_files.append((profile, src))

    distpath = os.path.abspath(args.distpath)
    workpath = os.path.abspath(args.workpath) if args.workpath else None
    os.makedirs(distpath, exist_ok=True)
    out = os.path.join(distpath, "WhisperTrad")

    # Only replace the WhisperTrad output folder; sibling files stay untouched.
    if os.path.isdir(out):
        shutil.rmtree(out, ignore_errors=True)
    elif os.path.exists(out):
        os.remove(out)

    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
           "--distpath", distpath]
    if workpath:
        cmd += ["--workpath", workpath]
    cmd.append("packaging/WhisperTradSlim.spec")
    print("running:", " ".join(cmd))
    _run_pyinstaller(cmd, runner=runner)

    if not os.path.isdir(out):
        raise SystemExit("build failed: %s not produced" % out)

    os.makedirs(out, exist_ok=True)
    shutil.copy2(uv_exe, os.path.join(out, "uv.exe"))
    req_dir = os.path.join(out, "requirements")
    os.makedirs(req_dir, exist_ok=True)
    for profile, src in profile_files:
        shutil.copy2(
            src, os.path.join(req_dir, "requirements-%s.txt" % profile))
    _copy_app_sources(REPO, os.path.join(out, "app"))

    icon_src = os.path.join(REPO, "assets", "whispertrad.ico")
    if not os.path.isfile(icon_src):
        raise SystemExit("missing icon: %s" % icon_src)
    icon_dst_dir = os.path.join(out, "app", "assets")
    os.makedirs(icon_dst_dir, exist_ok=True)
    shutil.copy2(icon_src, os.path.join(icon_dst_dir, "whispertrad.ico"))

    settings_path = _write_settings(out)
    print("wrote settings.json at", settings_path)
    stamp = build_stamp.write_stamp(out, repo_dir=REPO)
    print("wrote build stamp:", json.dumps(stamp))

    verify_slim_bundle(out)
    print("verify_slim_bundle: slim bundle OK")

    if args.zip:
        file_count, size_bytes = zip_slim_bundle(
            out, args.zip, compresslevel=args.compresslevel)
        print("zip: %d files, %.1f MB -> %s" % (
            file_count, size_bytes / (1024.0 * 1024.0),
            os.path.abspath(args.zip)))

    print("DONE ->", out)
    return out


if __name__ == "__main__":
    main()
