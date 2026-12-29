# autostart.py - the seam between WhisperTrad and Windows startup.
#
# One operation shape: ``is_enabled(reg)`` and ``set_enabled(reg, ...)`` around
# a HKCU Run-key value. The registry accessor is injectable so the module is
# unit-testable without touching the real registry; the default accessor talks
# to winreg. Dev runs register a pinned Python 3.10 pythonw invocation of
# whispertrad.py (windowed: no console pops at logon; the app logs to
# app.log); frozen builds register the exe path itself.
#
# The pin matters: ``_command_string`` must never blindly follow
# ``sys.executable``. The settings GUI can be (and has been) launched under a
# wrong interpreter (e.g. Python 3.14 via the py launcher default), which
# lacks the app deps (pystray et al.) — writing that interpreter into the Run
# key bricks logon startup (no tray, Settings unreachable). The one pinned
# interpreter lives in ``PINNED_PYTHONW``, kept in sync with
# start-whispertrad.bat's PY310W by test.
import os
import subprocess
import sys
import winreg

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "WhisperTrad"

# Explorer's approval stamp for the Run key (Task Manager > Startup apps /
# Settings > Startup apps writes here). A leading 0x02/0x06 means enabled;
# anything else (e.g. 0x01/0x03 + timestamp) means the user (or Windows)
# disabled the entry — the Run value stays but Explorer skips it at logon.
# Deleting our value here re-arms the entry (documented "delete to enable").
APPROVAL_KEY = (r"Software\Microsoft\Windows\CurrentVersion"
                r"\Explorer\StartupApproved\Run")

# Task Scheduler fallback: survives the approval toggle above (Task Manager
# never touches it) and adds a 30s logon delay so the GPU + audio stack has
# settled before the model warmup starts.
TASK_NAME = "WhisperTrad"
TASK_DELAY = "0000:30"

# The one dev interpreter for logon startup. Mirrors start-whispertrad.bat's
# PY310W; test_autostart pins them together so there is a single source of
# truth for "which Python runs the app".
PINNED_PYTHONW = (
    r"C:\Users\kevin\AppData\Local\Programs\Python\Python310\pythonw.exe"
)


def _resolve_dev_python(executable=None, version=None):
    """The windowed Python 3.10 that owns logon startup.

    Already on 3.10 -> the sibling ``pythonw.exe`` next to the running
    interpreter (windowed twin of the current ``python.exe``). Anywhere else
    (3.14, CI, ...) -> the pinned 3.10 ``pythonw``. Last resort (pinned path
    missing on a foreign machine) -> the running executable itself, so the
    seam never returns a dangling pointer it constructed.
    """
    exe = os.path.abspath(executable or sys.executable)
    ver = tuple(version if version is not None
                else tuple(sys.version_info[:2]))
    if ver[:2] == (3, 10):
        sibling = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.basename(exe).lower() == "pythonw.exe":
            return exe
        if os.path.exists(sibling):
            return sibling
        return exe
    if os.path.exists(PINNED_PYTHONW):
        return PINNED_PYTHONW
    sibling = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(sibling):
        return sibling
    return exe


def _command_string(frozen=None, exe=None, _executable=None, _version=None):
    """The Run-key command for this build shape.

    Frozen: the quoted exe path. Dev: when ``WHISPERTRAD_LAUNCHER_EXE`` is
    set (Slim launcher layout), the quoted launcher exe path; otherwise the
    pinned ``pythonw`` 3.10 invocation of whispertrad.py so a logon launch
    starts the app exactly like the launcher bat does (no console, full
    deps). ``_executable``/``_version`` are a test seam for "saved under the
    wrong interpreter".
    """
    frozen = frozen if frozen is not None else getattr(sys, "frozen", False)
    if frozen:
        exe = exe or os.path.abspath(sys.executable)
        return '"%s"' % exe
    launcher_exe = os.environ.get("WHISPERTRAD_LAUNCHER_EXE", "").strip()
    if launcher_exe:
        return '"%s"' % os.path.abspath(launcher_exe)
    py = _resolve_dev_python(executable=_executable, version=_version)
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "whispertrad.py")
    return '"%s" "%s"' % (py, script)


class _WinRegistry:
    """Default accessor: real winreg under HKCU\\Run."""

    def get(self, name):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_READ) as key:
                value, _ = winreg.QueryValueEx(key, name)
                return value
        except OSError:
            return None

    def set(self, name, value):
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete(self, name):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass  # already absent == the requested end state
        except OSError:
            raise  # real failures (e.g. permission) surface to the caller


_default_registry = _WinRegistry()


def _registry():
    return _default_registry


def is_enabled(reg=None):
    """True when the WhisperTrad Run key exists with a non-empty value."""
    reg = reg if reg is not None else _registry()
    value = reg.get(RUN_VALUE_NAME) if reg else None
    return bool(value)


def set_enabled(reg=None, enabled=True, command=None):
    """Create/remove the WhisperTrad Run key.

    ``command`` defaults to the current build shape via ``_command_string``.
    Returns False (and touches nothing) when the registry accessor is missing.
    """
    if reg is None:
        reg = _registry()
    if reg is None:
        return False
    if enabled:
        command = command if command is not None else _command_string()
        reg.set(RUN_VALUE_NAME, command)
    else:
        reg.delete(RUN_VALUE_NAME)
    return True


def apply_intent(reg=None, enabled=False, command=None,
                 sync_task=False, task_runner=None):
    """Reconcile startup with the persisted 開機自啟動 intent.

    Run key first (unchanged semantics when ``sync_task`` is False, so unit
    tests stay hermetic), then — when enabling — best-effort
    ``clear_approval_block`` so a past Task Manager disable cannot silently
    swallow the next logon. With ``sync_task`` True the Task Scheduler logon
    task (30s delayed, survives the approval toggle) is reconciled too.
    Returns ``"enabled"`` / ``"disabled"`` / ``"noop"`` aggregated over both
    channels. Registry failures (e.g. permission denied) propagate to the
    caller, which is responsible for surfacing them in the debug log —
    never swallowed here.
    """
    if reg is None:
        reg = _registry()
    if reg is None:
        raise RuntimeError("registry accessor unavailable")
    current = reg.get(RUN_VALUE_NAME)
    if enabled:
        command = command if command is not None else _command_string()
        run_result = "noop"
        if current != command:
            reg.set(RUN_VALUE_NAME, command)
            run_result = "enabled"
        # A stale Disabled stamp would swallow the next logon even with a
        # correct Run value — clear it whenever the intent is on.
        clear_approval_block()
        if not sync_task:
            return run_result
        task_on = task_is_enabled(task_runner)
        if not task_on or run_result == "enabled":
            ok = set_task_enabled(True, command=command,
                                  runner=task_runner)
            if ok:
                return "enabled"
            if run_result == "enabled":
                return "enabled"
            raise RuntimeError("scheduled-task create failed")
        return run_result
    if current is None:
        run_result = "noop"
    else:
        reg.delete(RUN_VALUE_NAME)
        run_result = "disabled"
    if not sync_task:
        return run_result
    if task_is_enabled(task_runner):
        ok = set_task_enabled(False, runner=task_runner)
        if ok:
            return "disabled"
        if run_result == "disabled":
            return "disabled"
        raise RuntimeError("scheduled-task delete failed")
    return run_result


def current_command():
    """The command that would be registered by ``set_enabled`` right now."""
    return _command_string()


def clear_approval_block():
    """Re-arm the Run entry after a Task Manager / Settings disable.

    Deletes our ``StartupApproved\\Run`` stamp so Explorer treats the Run
    value as enabled again. Returns True when the entry is (now) unblocked;
    missing stamp == already enabled == True. Never raises for a missing
    value; real failures return False so the caller can log them.
    """
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVAL_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, RUN_VALUE_NAME)
        return True
    except FileNotFoundError:
        return True  # no stamp == enabled
    except OSError:
        return False


class _SchtasksRunner:
    """Default Task Scheduler accessor: schtasks.exe, current user, logon."""

    def query(self):
        try:
            out = subprocess.run(
                ["schtasks", "/query", "/tn", TASK_NAME, "/fo", "LIST",
                 "/v"],
                capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return (1, "")
        text = (out.stdout or "") + (out.stderr or "")
        return (out.returncode, text)

    def create(self, command):
        try:
            out = subprocess.run(
                ["schtasks", "/create", "/tn", TASK_NAME,
                 "/tr", command, "/sc", "ONLOGON",
                 "/delay", TASK_DELAY, "/rl", "LIMITED", "/f"],
                capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return (1, "")
        return (out.returncode, (out.stdout or "") + (out.stderr or ""))

    def delete(self):
        try:
            out = subprocess.run(
                ["schtasks", "/delete", "/tn", TASK_NAME, "/f"],
                capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return (1, "")
        return (out.returncode, (out.stdout or "") + (out.stderr or ""))


_default_task_runner = _SchtasksRunner()


def _task_runner_or_default(runner):
    return runner if runner is not None else _default_task_runner


def task_is_enabled(runner=None):
    """True when the WhisperTrad logon task exists and is not Disabled."""
    runner = _task_runner_or_default(runner)
    try:
        rc, text = runner.query()
    except Exception:
        return False
    if rc != 0:
        return False
    for line in text.splitlines():
        if line.strip().lower().startswith("status:"):
            return "disabled" not in line.lower()
    return True  # queried fine but no Status line (locale) -> exists


def set_task_enabled(enabled=True, command=None, runner=None):
    """Create/delete the WhisperTrad logon task. Returns True on success."""
    runner = _task_runner_or_default(runner)
    try:
        if enabled:
            command = (command if command is not None
                       else _command_string())
            rc, _ = runner.create(command)
        else:
            rc, _ = runner.delete()
    except Exception:
        return False
    return rc == 0
