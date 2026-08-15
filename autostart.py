# autostart.py - the seam between WhisperTrad and Windows startup.
#
# One operation shape: ``is_enabled(reg)`` and ``set_enabled(reg, ...)`` around
# a HKCU Run-key value. The registry accessor is injectable so the module is
# unit-testable without touching the real registry; the default accessor talks
# to winreg. Dev runs register a python invocation of whispertrad.py; frozen
# builds register the exe path itself.
import os
import sys
import winreg

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "WhisperTrad"


def _command_string(frozen=None, exe=None):
    """The Run-key command for this build shape.

    Frozen: the quoted exe path. Dev: a python invocation of whispertrad.py
    so double-clicking the value starts the app exactly like running it.
    """
    frozen = frozen if frozen is not None else getattr(sys, "frozen", False)
    if frozen:
        exe = exe or os.path.abspath(sys.executable)
        return '"%s"' % exe
    py = os.path.abspath(sys.executable)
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


def apply_intent(reg=None, enabled=False, command=None):
    """Reconcile the Run key with the persisted 開機自啟動 intent.

    Touches the registry only when the current state differs from the intent,
    so saving unrelated settings never rewrites the key. Returns
    ``"enabled"`` / ``"disabled"`` / ``"noop"``. Registry failures (e.g.
    permission denied) propagate to the caller, which is responsible for
    surfacing them in the debug log — never swallowed here.
    """
    if reg is None:
        reg = _registry()
    if reg is None:
        raise RuntimeError("registry accessor unavailable")
    current = reg.get(RUN_VALUE_NAME)
    if enabled:
        command = command if command is not None else _command_string()
        if current == command:
            return "noop"
        reg.set(RUN_VALUE_NAME, command)
        return "enabled"
    if current is None:
        return "noop"
    reg.delete(RUN_VALUE_NAME)
    return "disabled"


def current_command():
    """The command that would be registered by ``set_enabled`` right now."""
    return _command_string()