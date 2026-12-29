"""Slim WhisperTrad runtime bootstrap (stdlib only).

Owns the on-disk layout beside ``WhisperTrad.exe`` and the four-step ``uv``
installation that builds an isolated Python 3.10 + CUDA AI environment under
``runtime/``. The launcher imports this module before PySide6 so a ready
runtime starts the app without loading any GUI framework.
"""
import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import datetime
from types import SimpleNamespace

SCHEMA_VERSION = 1
PYTORCH_INDEX_URL = "https://download.pytorch.org/whl/cu121"
VERIFY_IMPORT_CODE = (
    "import torch, torchaudio, funasr, faster_whisper, ctranslate2, "
    "PySide6, pystray, sounddevice, opencc, transformers, tokenizers, "
    "safetensors; assert torch.__version__.startswith('2.5'), "
    "torch.__version__"
)

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

_CANCEL_MESSAGE = "已取消安裝"


def runtime_paths(exe_dir):
    """Resolve every runtime path anchored at the launcher's folder."""
    exe_dir = os.path.abspath(exe_dir)
    runtime_dir = os.path.join(exe_dir, "runtime")
    venv_dir = os.path.join(runtime_dir, "venv")
    return SimpleNamespace(
        exe_dir=exe_dir,
        uv_exe=os.path.join(exe_dir, "uv.exe"),
        app_dir=os.path.join(exe_dir, "app"),
        req_file=os.path.join(exe_dir, "runtime-requirements.txt"),
        settings_file=os.path.join(exe_dir, "settings.json"),
        runtime_dir=runtime_dir,
        python_dir=os.path.join(runtime_dir, "python"),
        venv_dir=venv_dir,
        venv_python=os.path.join(venv_dir, "Scripts", "python.exe"),
        venv_pythonw=os.path.join(venv_dir, "Scripts", "pythonw.exe"),
        cache_dir=os.path.join(runtime_dir, "cache"),
        marker_file=os.path.join(runtime_dir, "runtime-ready.json"),
        log_file=os.path.join(runtime_dir, "bootstrap.log"),
    )


def requirements_sha256(req_file):
    """SHA-256 hex digest of the requirements file bytes."""
    with open(req_file, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def is_runtime_ready(paths):
    """True only when the venv, marker and requirements fingerprint all match.

    Every missing/corrupt/unreadable failure collapses to False: the launcher
    must never spawn a half-installed venv.
    """
    try:
        if not os.path.isfile(paths.venv_python):
            return False
        if not os.path.isfile(paths.venv_pythonw):
            return False
        if not os.path.isfile(paths.marker_file):
            return False
        with open(paths.marker_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return False
        if data.get("schema") != SCHEMA_VERSION:
            return False
        return (data.get("requirements_sha256")
                == requirements_sha256(paths.req_file))
    except Exception:
        return False


def disk_space_check(exe_dir, min_gb=8.0):
    """Return ``(enough, free_gb)`` using the nearest existing parent folder."""
    path = os.path.abspath(exe_dir)
    while not os.path.isdir(path):
        parent = os.path.dirname(path)
        if parent == path:
            return (False, 0.0)
        path = parent
    try:
        usage = shutil.disk_usage(path)
    except Exception:
        return (False, 0.0)
    free_gb = usage.free / (1024.0 ** 3)
    return (free_gb >= min_gb, free_gb)


def uv_env(paths, base_env=None):
    """Environment for uv with all caches/interpreters locked under runtime/."""
    env = dict(os.environ if base_env is None else base_env)
    env["UV_PYTHON_INSTALL_DIR"] = paths.python_dir
    env["UV_CACHE_DIR"] = paths.cache_dir
    env["PYTHONUTF8"] = "1"
    env["UV_NO_PROGRESS"] = "1"
    return env


def build_steps(paths):
    """The four ordered ``(label, command)`` install steps."""
    return [
        (
            "下載 Python 3.10 執行環境…",
            [paths.uv_exe, "python", "install", "3.10"],
        ),
        (
            "建立本地獨立環境…",
            [paths.uv_exe, "venv", paths.venv_dir, "--python", "3.10",
             "--clear"],
        ),
        (
            "下載並安裝 AI 語音組件（PyTorch CUDA / FunASR / Whisper）…",
            [paths.uv_exe, "pip", "install", "--python", paths.venv_python,
             "-r", paths.req_file, "--extra-index-url", PYTORCH_INDEX_URL,
             "--index-strategy", "unsafe-best-match"],
        ),
        (
            "驗證 AI 語音組件…",
            [paths.venv_python, "-c", VERIFY_IMPORT_CODE],
        ),
    ]


def write_marker(paths, req_sha):
    """Atomically write ``runtime/runtime-ready.json``."""
    os.makedirs(paths.runtime_dir, exist_ok=True)
    data = {
        "schema": SCHEMA_VERSION,
        "requirements_sha256": req_sha,
        "python": "3.10",
    }
    fd, tmp_path = tempfile.mkstemp(
        prefix=".runtime-ready-", suffix=".tmp", dir=paths.runtime_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp_path, paths.marker_file)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return data


def _is_cancelled(cancel_event):
    return cancel_event is not None and cancel_event.is_set()


def _timestamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _write_log(log_f, text):
    log_f.write("[%s] %s\n" % (_timestamp(), text))
    log_f.flush()


def _terminate_process(proc):
    """Terminate a child process, escalating to kill after 3 seconds."""
    try:
        proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=3)
        return
    except subprocess.TimeoutExpired:
        pass
    except TypeError:
        # Test doubles may expose wait() without a timeout parameter.
        try:
            proc.wait()
        except Exception:
            pass
        return
    except Exception:
        return
    try:
        proc.kill()
    except Exception:
        pass
    try:
        proc.wait(timeout=3)
    except Exception:
        pass


def _returncode(proc):
    rc = proc.wait()
    if rc is None:
        rc = getattr(proc, "returncode", 0)
    if rc is None:
        rc = 0
    return rc


def _stream_output(proc, cancel_event, on_line):
    """Pump process stdout lines, checking cancel_event while polling.

    A tiny reader thread keeps cancellation responsive even when the child is
    silent (the main thread wakes every 100 ms to check the event).
    """
    lines = queue.Queue()

    def reader():
        try:
            for raw in proc.stdout:
                lines.put(("line", raw))
        except Exception as exc:  # pragma: no cover - defensive
            lines.put(("error", exc))
        finally:
            lines.put(("eof", None))

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    while True:
        if _is_cancelled(cancel_event):
            return False
        try:
            kind, payload = lines.get(timeout=0.1)
        except queue.Empty:
            continue
        if kind == "eof":
            return True
        if kind == "error":
            raise payload
        line = str(payload).rstrip("\r\n")
        on_line(line)


def install_runtime(paths, on_stage=None, on_log=None, cancel_event=None,
                    popen=None):
    """Run the four uv steps and write the ready marker only on full success.

    Raises RuntimeError on missing prerequisites, cancellation, or any
    non-zero step exit. On any failure/cancel the marker is never written.
    """
    if not os.path.isfile(paths.uv_exe):
        raise RuntimeError("找不到 uv.exe：%s" % paths.uv_exe)
    if not os.path.isfile(paths.req_file):
        raise RuntimeError("找不到 runtime-requirements.txt：%s" % paths.req_file)

    if popen is None:
        popen = subprocess.Popen

    req_sha = requirements_sha256(paths.req_file)
    os.makedirs(paths.runtime_dir, exist_ok=True)
    os.makedirs(paths.python_dir, exist_ok=True)
    os.makedirs(paths.cache_dir, exist_ok=True)

    steps = build_steps(paths)
    total = len(steps)
    env = uv_env(paths)

    def emit_log(line):
        if on_log is not None:
            on_log(line)

    with open(paths.log_file, "a", encoding="utf-8", errors="replace") as log_f:
        try:
            for idx, (label, cmd) in enumerate(steps, 1):
                if _is_cancelled(cancel_event):
                    _write_log(log_f, _CANCEL_MESSAGE)
                    raise RuntimeError(_CANCEL_MESSAGE)
                if on_stage is not None:
                    on_stage(idx, total, label)
                _write_log(log_f, "=== 步驟 %d/%d：%s ===" % (
                    idx, total, label))
                proc = popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=CREATE_NO_WINDOW,
                    env=env,
                )

                def on_line(line):
                    _write_log(log_f, line)
                    emit_log(line)

                completed = _stream_output(proc, cancel_event, on_line)
                if not completed:
                    _terminate_process(proc)
                    _write_log(log_f, _CANCEL_MESSAGE)
                    raise RuntimeError(_CANCEL_MESSAGE)

                rc = _returncode(proc)
                if rc != 0:
                    message = "步驟失敗（%s，exit=%d）" % (label, int(rc))
                    _write_log(log_f, message)
                    raise RuntimeError(message)
            write_marker(paths, req_sha)
        except Exception as exc:
            try:
                _write_log(log_f, "安裝中止：%s" % exc)
            except Exception:
                pass
            raise


def launch_app(paths, popen=None, launcher_exe=None):
    """Spawn ``app/whispertrad.py`` with the venv pythonw in the background."""
    if popen is None:
        popen = subprocess.Popen
    env = dict(os.environ)
    env["WHISPERTRAD_USER_ROOT"] = os.path.abspath(paths.exe_dir)
    if launcher_exe is None:
        if getattr(sys, "frozen", False):
            launcher_exe = sys.executable
        else:
            launcher_exe = os.path.join(paths.exe_dir, "WhisperTrad.exe")
    env["WHISPERTRAD_LAUNCHER_EXE"] = os.path.abspath(launcher_exe)
    env["PYTHONUTF8"] = "1"

    cmd = [
        paths.venv_pythonw,
        os.path.join(paths.app_dir, "whispertrad.py"),
    ]
    creationflags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    return popen(
        cmd,
        cwd=paths.exe_dir,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=creationflags,
    )
