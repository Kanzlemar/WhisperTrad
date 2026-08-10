# Tests for the autostart seam — pure unittest with a fake registry.
import os
import sys
import unittest

from autostart import (
    RUN_VALUE_NAME,
    _command_string,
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


if __name__ == "__main__":
    unittest.main()