# Tests for the WhisperTrad bubble DPI bug.
#
# The floating bubble is a fixed-pixel Win32 layered window. Previously the
# process ran DPI-unaware, so Windows *virtualized* the bubble to 2x on hi-DPI
# displays; opening the settings GUI constructed a QApplication that flipped
# the whole process to per-monitor-aware, and the bubble visibly halved in
# size. The fix: declare per-monitor V2 awareness at startup and scale the
# bubble metrics by the device factor, so the on-screen size is identical with
# or without the settings GUI.
import ctypes
import io
import os
import sys
import tempfile
import threading
import traceback
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import whispertrad  # noqa: E402

USER32 = ctypes.WinDLL("user32")
SHCORE = ctypes.WinDLL("shcore")
KERNEL32 = ctypes.WinDLL("kernel32")


def process_awareness():
    GetAwareness = SHCORE.GetProcessDpiAwareness
    GetAwareness.restype = ctypes.c_long
    aware = ctypes.c_int()
    GetAwareness(ctypes.c_void_p(KERNEL32.GetCurrentProcess()), ctypes.byref(aware))
    return aware.value


class BubbleDpiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        whispertrad._set_dpi_aware()

    def test_process_becomes_per_monitor_aware(self):
        # The settings GUI (Qt) flips the process to per-monitor-aware; the app
        # must declare the same context up front so the flip is a no-op.
        self.assertEqual(process_awareness(), 2)

    def test_bubble_metrics_scale_with_dpi(self):
        scale = USER32.GetDpiForSystem() / 96.0
        b = whispertrad.Bubble(font_size=11)
        self.assertEqual(b._scale, scale)
        self.assertEqual(b.BODY, int(round(35 * scale)))
        self.assertEqual(b.font_size, int(round(11 * scale)))
        b.destroy()

    def test_bubble_size_stable_across_settings_open(self):
        # Simulate the app lifecycle: bubble alive, then the settings GUI
        # (QApplication) opens. A rebuilt bubble must be pixel-identical.
        a = whispertrad.Bubble(font_size=11)
        before = (a.BODY, a.ICON, a.font_size)
        a.destroy()

        from PySide6 import QtWidgets
        if QtWidgets.QApplication.instance() is None:
            QtWidgets.QApplication(sys.argv)

        b = whispertrad.Bubble(font_size=11)
        after = (b.BODY, b.ICON, b.font_size)
        b.destroy()
        self.assertEqual(after, before)

    def test_done_and_text_glyphs_are_opaque(self):
        # Regression: GDI DrawTextW writes alpha=0 for every glyph pixel of the
        # premultiplied DIB, so UpdateLayeredWindow blends those pixels to
        # transparent and the desktop shows through the characters instead of
        # the bubble body. The text overlay must bake a real alpha channel so
        # glyph pixels stay opaque.
        b = whispertrad.Bubble(font_size=11)
        try:
            for mode, text in (("done", "已貼入 · faster-whisper"),
                               ("text", "WhisperTrad ready · faster-whisper")):
                b._cnv_w, b._cnv_h = b._canvas_size(mode, text)
                body, w, h = b._render(mode, text, 0.0, 0.0)
                buf = b._overlay_text(body, mode, text)
                self.assertEqual((w, h), (b._cnv_w, b._cnv_h))

                touched = 0
                holes = 0
                for i in range(0, len(buf), 4):
                    if (buf[i] != body[i] or buf[i + 1] != body[i + 1]
                            or buf[i + 2] != body[i + 2]):
                        touched += 1
                        if buf[i + 3] < 200:
                            holes += 1
                # text was actually drawn into the pill...
                self.assertGreater(touched, 50)
                # ...and no glyph pixel lets the background show through
                self.assertEqual(holes, 0)
        finally:
            b.destroy()


class PauseQuitTest(unittest.TestCase):
    """Ticket 02 seams: hotkey pause guard + tray quit wiring."""

    def test_hotkey_allowed_true_when_not_paused(self):
        self.assertTrue(whispertrad.hotkey_allowed(False))

    def test_hotkey_allowed_false_when_paused(self):
        self.assertFalse(whispertrad.hotkey_allowed(True))


class LoggingSeamsTest(unittest.TestCase):
    """Ticket 01 seams: stdout/stderr redirect + excepthooks -> app.log."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.log_path = os.path.join(self._tmp.name, "app.log")

    def test_redirect_stdio_returns_append_handles_on_log_path(self):
        out, err = whispertrad.redirect_stdio(self.log_path)
        try:
            out.write("stdout line\n")
            err.write("stderr line\n")
            out.flush()
            err.flush()
            with open(self.log_path, "r", encoding="utf-8") as f:
                content = f.read()
            self.assertIn("stdout line", content)
            self.assertIn("stderr line", content)
        finally:
            out.close()
            err.close()

    def test_redirect_stdio_appends_across_calls(self):
        out1, err1 = whispertrad.redirect_stdio(self.log_path)
        out1.write("first\n")
        out1.flush()
        out1.close()
        err1.close()
        out2, err2 = whispertrad.redirect_stdio(self.log_path)
        try:
            out2.write("second\n")
            out2.flush()
            with open(self.log_path, "r", encoding="utf-8") as f:
                content = f.read()
            self.assertEqual(content, "first\nsecond\n")
        finally:
            out2.close()
            err2.close()

    def test_excepthooks_route_traceback_to_log(self):
        received = []

        def sink(msg):
            received.append(msg)

        main_hook, thread_hook = whispertrad.install_excepthooks(sink)
        try:
            try:
                raise ValueError("boom")
            except ValueError:
                exc_info = sys.exc_info()
            main_hook(*exc_info)
            args = threading.ExceptHookArgs(
                [exc_info[0], exc_info[1], exc_info[2], None])
            thread_hook(args)
        finally:
            sys.excepthook = sys.__excepthook__
            threading.excepthook = threading.__excepthook__
        self.assertEqual(len(received), 2)
        self.assertIn("ValueError: boom", received[0])
        self.assertIn("ValueError: boom", received[1])
        # both hooks carry a real formatted traceback, not a bare string
        self.assertIn("test_excepthooks_route_traceback_to_log", received[0])

    def test_excepthook_sink_error_does_not_raise(self):
        def sink(msg):
            raise RuntimeError("log failed")

        main_hook, _ = whispertrad.install_excepthooks(sink)
        try:
            try:
                raise ValueError("boom")
            except ValueError:
                exc_info = sys.exc_info()
            main_hook(*exc_info)  # must swallow, not raise
        finally:
            sys.excepthook = sys.__excepthook__
            threading.excepthook = threading.__excepthook__


if __name__ == "__main__":
    unittest.main()