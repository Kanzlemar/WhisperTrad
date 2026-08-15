# Tests for the autostart seam — pure unittest with a fake registry.
import os
import sys
import unittest

from autostart import (
    RUN_VALUE_NAME,
    _command_string,
    apply_intent,
    is_enabled,
    set_enabled,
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
    def test_dev_command_runs_this_script_with_python(self):
        """In dev, the Run value must be a python invocation of the app."""
        cmd = _command_string(frozen=False, exe="")
        self.assertIn("python", cmd)
        self.assertIn("whispertrad.py", cmd)

    def test_frozen_command_is_the_exe_path(self):
        """Frozen builds must register the exe itself, quoted."""
        cmd = _command_string(frozen=True, exe=r"C:\Apps\WhisperTrad.exe")
        self.assertEqual(cmd, '"%s"' % r"C:\Apps\WhisperTrad.exe")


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


if __name__ == "__main__":
    unittest.main()