"""Tests for tools/check.py subprocess guardrail coverage.

Every test builds a throwaway repo under a TemporaryDirectory and patches
check.ROOT, so the real working tree is never touched.
"""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SPEC = importlib.util.spec_from_file_location(
    "tools_check", os.path.join(_HERE, "tools", "check.py"))
check = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(check)

_NO_WINDOW_SNIPPET = (
    "import subprocess\n"
    "\n"
    "def helper():\n"
    "    return subprocess.run(['echo', 'hi'])\n"
)
_WITH_WINDOW_SNIPPET = (
    "import subprocess\n"
    "\n"
    "def helper():\n"
    "    return subprocess.run(\n"
    "        ['echo', 'hi'],\n"
    "        creationflags=subprocess.CREATE_NO_WINDOW,\n"
    "    )\n"
)


class SubprocessGuardrailTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.object(check, "ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _write(self, relpath, text):
        path = self.root / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_packaging_helper_without_create_no_window_fails(self):
        self._write("packaging/helper.py", _NO_WINDOW_SNIPPET)
        hits = check.check_subprocess_create_no_window()
        self.assertEqual(len(hits), 1)
        relpath, lineno, rule, _detail = hits[0]
        self.assertEqual(relpath, "packaging/helper.py")
        self.assertEqual(lineno, 4)
        self.assertEqual(rule, "subprocess-create-no-window")

    def test_packaging_helper_with_create_no_window_passes(self):
        self._write("packaging/helper.py", _WITH_WINDOW_SNIPPET)
        self.assertEqual(check.check_subprocess_create_no_window(), [])

    def test_packaging_build_without_create_no_window_is_allowlisted(self):
        self._write("packaging/build.py", _NO_WINDOW_SNIPPET)
        self.assertEqual(check.check_subprocess_create_no_window(), [])

    def test_root_autostart_is_still_allowlisted(self):
        self._write("autostart.py", _NO_WINDOW_SNIPPET)
        self.assertEqual(check.check_subprocess_create_no_window(), [])

    def test_missing_packaging_directory_does_not_crash(self):
        self._write("app.py", _NO_WINDOW_SNIPPET)
        self.assertFalse((self.root / "packaging").exists())
        self.assertEqual(check._packaging_py_files(), [])
        hits = check.check_subprocess_create_no_window()
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][0], "app.py")


if __name__ == "__main__":
    unittest.main()
