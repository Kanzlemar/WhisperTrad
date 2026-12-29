# Tests for the autostart seam — pure unittest with a fake registry.
import os
import re
import sys
import unittest
from unittest import mock

import autostart
from autostart import (
    PINNED_PYTHONW,
    RUN_VALUE_NAME,
    TASK_NAME,
    _command_string,
    apply_intent,
    is_enabled,
    set_enabled,
    set_task_enabled,
    task_is_enabled,
)


class _FakeRegistry:
    """A minimal dict-backed registry for the Run key under HKCU."""

    def __init__(self):
        self.values = {}

    def get(self, name):
        return self.values.get(name)

    def set(self, name, value):
        self.values[name] = value

    def delete(self, name):
        self.values.pop(name, None)


class _CountingRegistry(_FakeRegistry):
    """Fake registry that counts every mutation, for idempotence asserts."""

    def __init__(self):
        super().__init__()
        self.set_calls = 0
        self.delete_calls = 0

    def set(self, name, value):
        self.set_calls += 1
        return super().set(name, value)

    def delete(self, name):
        self.delete_calls += 1
        return super().delete(name)


class CommandStringTest(unittest.TestCase):
    def setUp(self):
        self._saved_launcher = os.environ.pop(
            "WHISPERTRAD_LAUNCHER_EXE", None)

    def tearDown(self):
        if self._saved_launcher is not None:
            os.environ["WHISPERTRAD_LAUNCHER_EXE"] = self._saved_launcher

    def test_dev_command_runs_this_script_with_python(self):
        """In dev, the Run value must be a python invocation of the app."""
        cmd = _command_string(frozen=False, exe="")
        self.assertIn("python", cmd)
        self.assertIn("whispertrad.py", cmd)

    def test_frozen_command_is_the_exe_path(self):
        """Frozen builds must register the exe itself, quoted."""
        cmd = _command_string(frozen=True, exe=r"C:\Apps\WhisperTrad.exe")
        self.assertEqual(cmd, '"%s"' % r"C:\Apps\WhisperTrad.exe")

    def test_launcher_exe_overrides_dev_command(self):
        """Slim launcher: register WhisperTrad.exe instead of pythonw."""
        launcher = os.path.join(
            "C:", os.sep, "Apps", "WhisperTrad", "WhisperTrad.exe")
        with mock.patch.dict(
                os.environ, {"WHISPERTRAD_LAUNCHER_EXE": launcher}):
            cmd = _command_string(frozen=False)
        self.assertEqual(cmd, '"%s"' % os.path.abspath(launcher))
        self.assertNotIn("whispertrad.py", cmd)

    def test_blank_launcher_exe_keeps_dev_command(self):
        """Whitespace-only WHISPERTRAD_LAUNCHER_EXE counts as unset."""
        with mock.patch.dict(
                os.environ, {"WHISPERTRAD_LAUNCHER_EXE": "   "}):
            cmd = _command_string(frozen=False, exe="")
        self.assertIn("python", cmd)
        self.assertIn("whispertrad.py", cmd)

    def test_unset_launcher_exe_keeps_dev_command(self):
        """With the env var unset, dev command behavior is unchanged."""
        env = {k: v for k, v in os.environ.items()
               if k != "WHISPERTRAD_LAUNCHER_EXE"}
        with mock.patch.dict(os.environ, env, clear=True):
            cmd = _command_string(frozen=False, exe="")
        self.assertIn("python", cmd)
        self.assertIn("whispertrad.py", cmd)

    def test_frozen_ignores_launcher_exe(self):
        """Frozen builds ignore WHISPERTRAD_LAUNCHER_EXE."""
        launcher = os.path.join(
            "C:", os.sep, "Apps", "WhisperTrad", "WhisperTrad.exe")
        with mock.patch.dict(
                os.environ, {"WHISPERTRAD_LAUNCHER_EXE": launcher}):
            cmd = _command_string(frozen=True, exe=r"C:\Other\WhisperTrad.exe")
        self.assertEqual(cmd, '"%s"' % r"C:\Other\WhisperTrad.exe")


class DevCommandPinTest(unittest.TestCase):
    """Logon startup must pin the windowed 3.10 interpreter, never whatever
    interpreter happened to save the settings (3.14 bricks the tray)."""

    def setUp(self):
        self._saved_launcher = os.environ.pop(
            "WHISPERTRAD_LAUNCHER_EXE", None)

    def tearDown(self):
        if self._saved_launcher is not None:
            os.environ["WHISPERTRAD_LAUNCHER_EXE"] = self._saved_launcher

    def test_dev_command_uses_pythonw(self):
        """The dev Run value must be windowed (no console pop at logon)."""
        with mock.patch.object(autostart.os.path, "exists",
                               return_value=True):
            cmd = _command_string(
                frozen=False,
                _executable=r"C:\Users\kevin\AppData\Local\Programs"
                            r"\Python\Python310\python.exe",
                _version=(3, 10))
        first = re.findall(r'"([^"]+)"', cmd)[0]
        self.assertEqual(os.path.basename(first).lower(), "pythonw.exe")
        self.assertIn("whispertrad.py", cmd)

    def test_dev_command_pins_310_when_saved_under_314(self):
        """Saving under 3.14 must still write the pinned 3.10 pythonw."""
        with mock.patch.object(autostart.os.path, "exists",
                               return_value=True):
            cmd = _command_string(frozen=False,
                                  _executable=r"C:\Python314\python.exe",
                                  _version=(3, 14))
        self.assertIn(PINNED_PYTHONW, cmd)
        self.assertNotIn("Python314", cmd)
        self.assertNotIn("python.exe\"", cmd.replace("pythonw.exe\"", ""))

    def test_stale_314_command_rewrites_on_apply(self):
        """A 3.14-era Run value self-heals to the pinned command on apply."""
        stale = ('"C:\\Python314\\python.exe" '
                 '"D:\\Kevin\\Git-Repo\\WhisperTrad\\whispertrad.py"')
        reg = _CountingRegistry()
        reg.set(RUN_VALUE_NAME, stale)
        reg.set_calls = 0
        with mock.patch.object(autostart.os.path, "exists",
                               return_value=True):
            fresh = _command_string(frozen=False,
                                    _executable=r"C:\Python314\python.exe",
                                    _version=(3, 14))
            result = apply_intent(reg, enabled=True,
                                  command=fresh)
        self.assertEqual(result, "enabled")
        self.assertEqual(reg.get(RUN_VALUE_NAME), fresh)
        self.assertNotIn("Python314", reg.get(RUN_VALUE_NAME))

    def test_bat_and_autostart_agree_on_interpreter(self):
        """start-whispertrad.bat's PY310W is the single source of truth."""
        bat = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "start-whispertrad.bat")
        with open(bat, "rb") as f:
            data = f.read().decode("utf-8", errors="replace")
        m = re.search(r'set "PY310W=([^"]+)"', data)
        self.assertIsNotNone(m, "bat must pin PY310W")
        self.assertEqual(m.group(1), PINNED_PYTHONW)


class AutostartTest(unittest.TestCase):
    def setUp(self):
        self._reg_states = []

    def _fake_factory(self):
        reg = _FakeRegistry()
        return reg

    def test_not_enabled_when_run_key_absent(self):
        reg = _FakeRegistry()
        self.assertFalse(is_enabled(reg))

    def test_registers_command_string(self):
        reg = _FakeRegistry()
        self.assertTrue(set_enabled(reg, command=r'"C:\x\WhisperTrad.exe"'))
        self.assertEqual(reg.get(RUN_VALUE_NAME),
                         '"%s"' % r"C:\x\WhisperTrad.exe")
        self.assertTrue(is_enabled(reg))

    def test_disables_and_reads_absent(self):
        reg = _FakeRegistry()
        set_enabled(reg, command='test')
        set_enabled(reg, enabled=False)
        self.assertFalse(is_enabled(reg))
        self.assertIsNone(reg.get(RUN_VALUE_NAME))


class ApplyIntentTest(unittest.TestCase):
    def test_enable_when_absent_installs_once(self):
        reg = _CountingRegistry()
        cmd = r'"C:\x\WhisperTrad.exe"'
        self.assertEqual(apply_intent(reg, enabled=True, command=cmd), "enabled")
        self.assertEqual(reg.get(RUN_VALUE_NAME), cmd)
        self.assertEqual(reg.set_calls, 1)

    def test_enable_when_already_present_is_a_noop(self):
        """Applying an already-installed intent must not touch the Run key."""
        reg = _CountingRegistry()
        cmd = r'"C:\x\WhisperTrad.exe"'
        apply_intent(reg, enabled=True, command=cmd)
        self.assertEqual(apply_intent(reg, enabled=True, command=cmd), "noop")
        self.assertEqual(reg.set_calls, 1)
        self.assertEqual(reg.get(RUN_VALUE_NAME), cmd)

    def test_disable_when_absent_is_a_noop(self):
        reg = _CountingRegistry()
        self.assertEqual(apply_intent(reg, enabled=False), "noop")
        self.assertEqual(reg.delete_calls, 0)
        self.assertEqual(reg.set_calls, 0)

    def test_disable_when_present_removes(self):
        reg = _CountingRegistry()
        apply_intent(reg, enabled=True, command="x")
        self.assertEqual(apply_intent(reg, enabled=False), "disabled")
        self.assertIsNone(reg.get(RUN_VALUE_NAME))
        self.assertEqual(reg.delete_calls, 1)

    def test_different_command_rewrites_when_enabling(self):
        """A build-shape change (dev -> frozen command) re-arms the key."""
        reg = _CountingRegistry()
        apply_intent(reg, enabled=True, command="old")
        self.assertEqual(apply_intent(reg, enabled=True, command="new"), "enabled")
        self.assertEqual(reg.get(RUN_VALUE_NAME), "new")

    def test_set_failure_propagates(self):
        class _Flaky(_CountingRegistry):
            def set(self, name, value):
                raise PermissionError("denied")

        with self.assertRaises(PermissionError):
            apply_intent(_Flaky(), enabled=True, command="x")

    def test_delete_failure_propagates(self):
        class _Flaky(_CountingRegistry):
            def delete(self, name):
                raise PermissionError("denied")

        reg = _Flaky()
        apply_intent(reg, enabled=True, command="x")
        with self.assertRaises(PermissionError):
            apply_intent(reg, enabled=False)


class _FakeTaskRunner:
    """In-memory schtasks: exists flag + status line, counts mutations."""

    def __init__(self, exists=False, status="Ready"):
        self.exists = exists
        self.status = status
        self.created = []
        self.delete_calls = 0

    def query(self):
        if not self.exists:
            return (1, "ERROR: The system cannot find the file specified.")
        return (0, "TaskName: %s\nStatus: %s\n" % (TASK_NAME, self.status))

    def create(self, command):
        self.created.append(command)
        self.exists = True
        self.status = "Ready"
        return (0, "SUCCESS")

    def delete(self):
        self.delete_calls += 1
        self.exists = False
        return (0, "SUCCESS")


class TaskSchedulerTest(unittest.TestCase):
    def test_missing_task_is_not_enabled(self):
        self.assertFalse(task_is_enabled(_FakeTaskRunner(exists=False)))

    def test_ready_task_is_enabled(self):
        self.assertTrue(task_is_enabled(_FakeTaskRunner(exists=True)))

    def test_disabled_task_is_not_enabled(self):
        self.assertFalse(task_is_enabled(
            _FakeTaskRunner(exists=True, status="Disabled")))

    def test_query_failure_is_not_enabled(self):
        class _Boom:
            def query(self):
                raise OSError("no schtasks")
        self.assertFalse(task_is_enabled(_Boom()))

    def test_enable_creates_logon_task_with_current_command(self):
        runner = _FakeTaskRunner(exists=False)
        cmd = r'"C:\x\WhisperTrad.exe"'
        self.assertTrue(set_task_enabled(True, command=cmd, runner=runner))
        self.assertTrue(runner.exists)
        self.assertEqual(runner.created, [cmd])

    def test_disable_removes_task(self):
        runner = _FakeTaskRunner(exists=True)
        self.assertTrue(set_task_enabled(False, runner=runner))
        self.assertFalse(runner.exists)
        self.assertEqual(runner.delete_calls, 1)

    def test_create_failure_returns_false(self):
        class _Fail(_FakeTaskRunner):
            def create(self, command):
                return (1, "denied")
        self.assertFalse(set_task_enabled(True, command="x",
                                          runner=_Fail()))


class ApplyIntentTaskSyncTest(unittest.TestCase):
    """apply_intent(sync_task=True): Run key + logon task move together."""

    def _apply(self, reg, runner, **kw):
        with mock.patch.object(autostart, "clear_approval_block",
                               return_value=True):
            return apply_intent(reg, sync_task=True, task_runner=runner,
                                **kw)

    def test_enable_arms_both_channels(self):
        reg = _CountingRegistry()
        runner = _FakeTaskRunner(exists=False)
        cmd = r'"C:\x\WhisperTrad.exe"'
        self.assertEqual(
            self._apply(reg, runner, enabled=True, command=cmd), "enabled")
        self.assertEqual(reg.get(RUN_VALUE_NAME), cmd)
        self.assertTrue(runner.exists)

    def test_enable_when_both_armed_is_noop(self):
        reg = _CountingRegistry()
        runner = _FakeTaskRunner(exists=True)
        cmd = r'"C:\x\WhisperTrad.exe"'
        reg.set(RUN_VALUE_NAME, cmd)
        reg.set_calls = 0
        self.assertEqual(
            self._apply(reg, runner, enabled=True, command=cmd), "noop")
        self.assertEqual(reg.set_calls, 0)
        self.assertEqual(runner.created, [])

    def test_enable_repairs_task_when_run_key_already_correct(self):
        """The Sep-2026 shape: Run key fine, task missing -> task created."""
        reg = _CountingRegistry()
        runner = _FakeTaskRunner(exists=False)
        cmd = r'"C:\x\WhisperTrad.exe"'
        reg.set(RUN_VALUE_NAME, cmd)
        self.assertEqual(
            self._apply(reg, runner, enabled=True, command=cmd), "enabled")
        self.assertTrue(runner.exists)

    def test_disable_clears_both_channels(self):
        reg = _CountingRegistry()
        runner = _FakeTaskRunner(exists=True)
        reg.set(RUN_VALUE_NAME, "x")
        self.assertEqual(
            self._apply(reg, runner, enabled=False), "disabled")
        self.assertIsNone(reg.get(RUN_VALUE_NAME))
        self.assertFalse(runner.exists)

    def test_disable_when_both_absent_is_noop(self):
        reg = _CountingRegistry()
        runner = _FakeTaskRunner(exists=False)
        self.assertEqual(
            self._apply(reg, runner, enabled=False), "noop")
        self.assertEqual(reg.delete_calls, 0)
        self.assertEqual(runner.delete_calls, 0)

    def test_legacy_path_without_sync_task_never_touches_task(self):
        """apply_intent() with no sync_task keeps the old hermetic shape."""
        reg = _CountingRegistry()
        runner = _FakeTaskRunner(exists=False)
        with mock.patch.object(autostart, "clear_approval_block",
                               return_value=True):
            apply_intent(reg, enabled=True, command="x")
        self.assertFalse(runner.exists)
        self.assertEqual(runner.created, [])


if __name__ == "__main__":
    unittest.main()
