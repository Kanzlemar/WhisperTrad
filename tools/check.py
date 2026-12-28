#!/usr/bin/env python3
"""WhisperTrad repo checks (stdlib only).

Static guardrails always run. Without --fast, the unittest suite runs too.
--install-hook writes .git/hooks/pre-commit to run the fast checks.
"""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FAKE_Z_DRIVE_RE = re.compile(r"""["']Z:["']""")
SUBPROCESS_RUN = "subprocess.run("
CREATE_NO_WINDOW = "CREATE_NO_WINDOW"
LEGACY_GLOSSARY_TERM = "推介表"

# Pre-existing exceptions, kept inline so the reason travels with the entry.
SUBPROCESS_ALLOWLIST = {
    "autostart.py",  # pre-existing Windows helper, predates the guardrail
    "build_stamp.py",  # pre-existing build helper, predates the guardrail
    "packaging/build.py",  # interactive CLI build script, not a windowed runtime
}
GLOSSARY_ALLOWLIST = {
    "model_manager.py",  # old comments still use the legacy glossary term
}

HOOK_CONTENT = (
    "#!/bin/sh\n"
    ".venv/Scripts/python.exe tools/check.py --fast\n"
)


def _root_py_files():
    return sorted(p for p in ROOT.glob("*.py") if p.is_file())


def _packaging_py_files():
    packaging_dir = ROOT / "packaging"
    if not packaging_dir.is_dir():
        return []
    return sorted(p for p in packaging_dir.glob("*.py") if p.is_file())


def _read_lines(path):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read().splitlines()


def _rel(path):
    return path.relative_to(ROOT).as_posix()


def _hit(path, lineno, rule, detail):
    return (_rel(path), lineno, rule, detail)


def check_no_fake_z_drive():
    """No fake "Z:" drive paths in root test_*.py files."""
    hits = []
    for path in _root_py_files():
        if not (path.name.startswith("test_") and path.name.endswith(".py")):
            continue
        for lineno, line in enumerate(_read_lines(path), 1):
            if line.lstrip().startswith("#"):
                continue
            if FAKE_Z_DRIVE_RE.search(line):
                hits.append(_hit(path, lineno, "no-fake-z-drive",
                                 'fake "Z:" drive path in test'))
    return hits


def check_subprocess_create_no_window():
    """Non-test root *.py and packaging/*.py using subprocess.run() must
    suppress console windows."""
    hits = []
    for path in _root_py_files() + _packaging_py_files():
        if path.name.startswith("test_"):
            continue
        if _rel(path) in SUBPROCESS_ALLOWLIST:
            continue
        lines = _read_lines(path)
        text = "\n".join(lines)
        if SUBPROCESS_RUN not in text or CREATE_NO_WINDOW in text:
            continue
        for lineno, line in enumerate(lines, 1):
            if SUBPROCESS_RUN in line:
                hits.append(_hit(
                    path, lineno, "subprocess-create-no-window",
                    "subprocess.run() without CREATE_NO_WINDOW"))
    return hits


def check_glossary_term_drift():
    """No legacy 推介表 term in root *.py files."""
    hits = []
    for path in _root_py_files():
        if path.name in GLOSSARY_ALLOWLIST:
            continue
        for lineno, line in enumerate(_read_lines(path), 1):
            if LEGACY_GLOSSARY_TERM in line:
                hits.append(_hit(
                    path, lineno, "glossary-term-drift",
                    "legacy term 推介表; use 語言→模型推薦表"))
    return hits


STATIC_CHECKS = (
    check_no_fake_z_drive,
    check_subprocess_create_no_window,
    check_glossary_term_drift,
)


def _green(text):
    if sys.stdout.isatty() and "NO_COLOR" not in os.environ:
        return "\x1b[32m" + text + "\x1b[0m"
    return text


def install_hook():
    hook = ROOT / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(parents=True, exist_ok=True)
    with open(hook, "w", encoding="utf-8", newline="\n") as f:
        f.write(HOOK_CONTENT)
    try:
        os.chmod(hook, 0o755)
    except OSError:
        pass
    print(f"installed pre-commit hook: {hook}")
    return 0


def run_tests():
    cmd = [sys.executable, "-m", "unittest", "discover", "-p", "test_*.py"]
    return subprocess.run(cmd, cwd=str(ROOT)).returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast", action="store_true",
                        help="run static guardrails only")
    parser.add_argument("--install-hook", action="store_true",
                        help="write .git/hooks/pre-commit and exit")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass

    if args.install_hook:
        return install_hook()

    hits = []
    for check in STATIC_CHECKS:
        hits.extend(check())

    for relpath, lineno, rule, detail in hits:
        print(f"{relpath}:{lineno}: {rule}: {detail}")
    if hits:
        print(f"FAIL: {len(hits)} guardrail violation(s)")
        return 1

    if args.fast:
        print(_green("OK: static guardrails passed"))
        return 0

    print(_green("OK: static guardrails passed; running unit tests"))
    code = run_tests()
    if code != 0:
        print("FAIL: unit tests failed")
        return code
    print(_green("OK: static guardrails and unit tests passed"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
