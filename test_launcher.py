# Regression tests for start-whispertrad.bat.
#
# The launcher was committed with LF-only line endings. cmd.exe misparses
# LF-only batch files (line-merge quirk): the set/start lines broke and the
# rem-comment words leaked into argv, so launching fell through to the .py
# file association ("py.exe" -> newest Python = 3.14) instead of the pinned
# Python 3.10 pythonw. Result: app ran but had no tray icon (no pystray in
# 3.14), leaving Settings unreachable. Batch files must be CRLF.
import os
import unittest


class LauncherBatLineEndingsTest(unittest.TestCase):
    """cmd.exe requires CRLF; LF-only made the launcher start Python 3.14."""

    def setUp(self):
        self.bat_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "start-whispertrad.bat")
        with open(self.bat_path, "rb") as f:
            self.data = f.read()

    def test_bat_uses_crlf_line_endings(self):
        self.assertTrue(len(self.data) > 0, "bat file is empty")
        self.assertNotIn(b"\n", self.data.replace(b"\r\n", b""),
                         "bare LF found: cmd.exe will misparse the launcher")

    def test_bat_pins_pythonw_path(self):
        self.assertIn(b"pythonw.exe", self.data)

    def test_whispertrad_py_shebang_pins_python310(self):
        """Direct .py double-clicks go through py.exe, which otherwise picks
        the newest interpreter (3.14: no pystray -> dead tray). The virtual
        shebang makes py.exe choose 3.10 even for accidental direct opens.
        The file carries a historical UTF-8 BOM; py.exe strips it before
        matching the shebang."""
        py_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "whispertrad.py")
        with open(py_path, "rb") as f:
            head = f.read(32)
        if head.startswith(b"\xef\xbb\xbf"):
            head = head[3:]
        self.assertTrue(head.startswith(b"#! python3.10"),
                        "first line must pin python3.10 for py.exe, got %r"
                        % (head.splitlines() or [b"<empty>"],))


if __name__ == "__main__":
    unittest.main()
