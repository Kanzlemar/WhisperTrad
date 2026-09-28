# build_stamp.py - the exe's provenance fingerprint.
#
# A bug report from the portable build used to be unmatchable to a commit.
# The packaging script now stamps the bundle: a small JSON file at the
# writable user root beside the exe (short commit hash, UTC build time,
# builder Python version). The startup banner logs it once; dev runs have no
# stamp and say so. Reading is best-effort — an absent or corrupt stamp is
# treated as "dev" and no exception path can reach the user or block boot.
import json
import os
import platform
import subprocess
from datetime import datetime, timezone

# The stamp's filename, owned here and mirrored by paths.build_stamp_file().
# packaging/build.py must write exactly this name beside the exe, otherwise
# the app's banner reads a path that does not exist and silently reports
# "dev run" for a real packaged build.
STAMP_FILENAME = "build.json"


def _stamp_path(path):
    """Normalise a stamp target to a file path.

    Accepts either the stamp *file* or the bundle *directory* it lives in, so
    a caller holding ``dist/WhisperTrad`` cannot accidentally ``open()`` a
    directory. ``open(dir, "w")`` raises PermissionError on Windows only
    *after* a 20-minute PyInstaller build, which is exactly the trap this
    guards.
    """
    if os.path.isdir(path):
        return os.path.join(path, STAMP_FILENAME)
    return path


def _default_git_short_hash(repo_dir=None):
    """The real git lookup used by the packaging script."""
    out = subprocess.run(
        ["git", "-C", repo_dir or ".", "rev-parse", "--short", "HEAD"],
        capture_output=True, text=True, check=True)
    return out.stdout.strip()


def _now_utc():
    return datetime.now(timezone.utc)


def write_stamp(path, repo_dir=None, git_short_hash=None, now=None):
    """Write the build fingerprint JSON at ``path`` (the user root).

    Called by packaging/build.py after the bundle is laid down. ``path`` may
    be the bundle directory or the stamp file itself — a directory is
    normalised to ``<dir>/build.json``. ``repo_dir`` anchors the default git
    lookup; ``git_short_hash`` (zero-arg) and ``now`` are injectable so tests
    never need a real repo state or clock.
    """
    path = _stamp_path(path)
    short_hash = git_short_hash or (
        lambda: _default_git_short_hash(repo_dir))
    stamp_dt = now or _now_utc()
    data = {
        "commit": short_hash(),
        "built_utc": stamp_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "python": platform.python_version(),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return data


def read_stamp(path):
    """The parsed stamp dict, or None when absent/unreadable/not an object.

    Best-effort by contract: every failure mode — missing file, corrupt
    JSON, wrong shape — collapses to None.
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def banner_line(path):
    """The one startup log line describing this build.

    With a readable stamp: ``build <hash> @ <date>``. Without one (dev run,
    or a corrupt stamp) the line says it's a dev run. Missing fields degrade
    to "?" instead of raising.
    """
    stamp = read_stamp(path)
    if not stamp:
        return "dev run (no build stamp)"
    return "build %s @ %s" % (stamp.get("commit", "?"),
                              stamp.get("built_utc", "?"))
