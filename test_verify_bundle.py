"""Tests for packaging/verify_bundle.py integrity-label regression guard.

The exe must not inherit a Low/Untrusted mandatory label from a sandboxed
repo: under UIPI that blocks the tray icon and the Ctrl+Win hotkey. All tests
use a fake runner and never invoke the real icacls.
"""
import importlib.util
import os
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SPEC = importlib.util.spec_from_file_location(
    "verify_bundle", os.path.join(_HERE, "packaging", "verify_bundle.py"))
verify_bundle = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(verify_bundle)


class _FakeResult:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


class CheckIntegrityLabelTest(unittest.TestCase):
    def test_low_mandatory_level_fails_with_uipi_message(self):
        output = ("C:\\dist\\WhisperTrad\\WhisperTrad.exe "
                  "Mandatory Label\\Low Mandatory Level:(I)(NW)\n"
                  "                BUILTIN\\Administrators:(I)(F)\n")
        runner = lambda path: _FakeResult(stdout=output)
        ok, detail = verify_bundle.check_integrity_label(
            r"C:\dist\WhisperTrad\WhisperTrad.exe", runner=runner)
        self.assertFalse(ok)
        self.assertIn("LOW INTEGRITY", detail)
        self.assertIn("WhisperTrad.exe", detail)
        self.assertIn("Ctrl+Win", detail)

    def test_untrusted_mandatory_level_fails(self):
        output = ("Mandatory Label\\Untrusted Mandatory Level:(I)(NW)\n")
        runner = lambda path: _FakeResult(stdout=output)
        ok, detail = verify_bundle.check_integrity_label(
            r"C:\dist\WhisperTrad\WhisperTrad.exe", runner=runner)
        self.assertFalse(ok)
        self.assertIn("LOW INTEGRITY", detail)

    def test_clean_medium_acl_passes(self):
        output = ("C:\\dist\\WhisperTrad\\WhisperTrad.exe "
                  "BUILTIN\\Users:(I)(RX)\n"
                  "                BUILTIN\\Administrators:(I)(F)\n")
        runner = lambda path: _FakeResult(stdout=output)
        ok, detail = verify_bundle.check_integrity_label(
            r"C:\dist\WhisperTrad\WhisperTrad.exe", runner=runner)
        self.assertTrue(ok)
        self.assertEqual(detail, "integrity OK")

    def test_nonzero_exit_code_fails(self):
        runner = lambda path: _FakeResult(
            stderr="Access is denied.", returncode=5)
        ok, detail = verify_bundle.check_integrity_label(
            r"C:\dist\WhisperTrad\WhisperTrad.exe", runner=runner)
        self.assertFalse(ok)
        self.assertIn("icacls failed", detail)

    def test_case_insensitive_label_match(self):
        output = "mandatory label\\LOW MANDATORY LEVEL:(I)(NW)\n"
        runner = lambda path: _FakeResult(stdout=output)
        ok, _ = verify_bundle.check_integrity_label(
            r"C:\dist\WhisperTrad\WhisperTrad.exe", runner=runner)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
