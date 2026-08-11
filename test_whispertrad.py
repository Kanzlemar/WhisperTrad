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
import os
import sys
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


if __name__ == "__main__":
    unittest.main()