# Tests for bubble.py — the Win32 Layered Window floating status bubble.
import ctypes
import os
import random
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bubble  # noqa: E402
from bubble import Bubble, bubble_position  # noqa: E402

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
        bubble.set_dpi_aware()

    def test_process_becomes_per_monitor_aware(self):
        # The settings GUI (Qt) flips the process to per-monitor-aware; the app
        # must declare the same context up front so the flip is a no-op.
        self.assertEqual(process_awareness(), 2)

    def test_bubble_metrics_scale_with_dpi(self):
        scale = USER32.GetDpiForSystem() / 96.0
        b = Bubble(font_size=11)
        self.assertEqual(b._scale, scale)
        self.assertEqual(b.BODY, int(round(35 * scale)))
        self.assertEqual(b.font_size, int(round(11 * scale)))
        b.destroy()

    def test_bubble_size_stable_across_settings_open(self):
        # Simulate the app lifecycle: bubble alive, then the settings GUI
        # (QApplication) opens. A rebuilt bubble must be pixel-identical.
        a = Bubble(font_size=11)
        before = (a.BODY, a.ICON, a.font_size)
        a.destroy()

        from PySide6 import QtWidgets
        if QtWidgets.QApplication.instance() is None:
            QtWidgets.QApplication(sys.argv)

        b = Bubble(font_size=11)
        after = (b.BODY, b.ICON, b.font_size)
        b.destroy()
        self.assertEqual(after, before)

    def test_done_and_text_glyphs_are_opaque(self):
        # Regression: GDI DrawTextW writes alpha=0 for every glyph pixel of the
        # premultiplied DIB, so UpdateLayeredWindow blends those pixels to
        # transparent and the desktop shows through the characters instead of
        # the bubble body. The text overlay must bake a real alpha channel so
        # glyph pixels stay opaque.
        b = Bubble(font_size=11)
        try:
            for mode, text in (("done", "已貼入 · faster-whisper"),
                               ("text", "WhisperTrad ready · faster-whisper")):
                w, h = b._canvas_size(mode, text)
                b._cnv_w, b._cnv_h = w, h
                body, rw, rh = b._render(mode, text, 0.0, 0.0, w, h)
                buf = b._overlay_text(body, mode, text, w, h)
                self.assertEqual((rw, rh), (w, h))

                touched = 0
                holes = 0
                for i in range(0, len(buf), 4):
                    if (buf[i] != body[i] or buf[i + 1] != body[i + 1]
                            or buf[i + 2] != body[i + 2]):
                        touched += 1
                        if buf[i + 3] < 200:
                            holes += 1
                self.assertGreater(touched, 50)
                self.assertEqual(holes, 0)
        finally:
            b.destroy()


class BubblePositionTest(unittest.TestCase):
    def test_bubble_position_centers_horizontally_near_bottom(self):
        w, h = 100, 50
        x, y = bubble_position(w, h)
        sw = USER32.GetSystemMetrics(0)
        sh = USER32.GetSystemMetrics(1)
        self.assertEqual(x, max(0, (sw - w) // 2))
        self.assertEqual(y, max(0, sh - h - 100))


class BubbleLifecycleTest(unittest.TestCase):
    def test_bubble_canvas_sizes_per_mode(self):
        b = Bubble(font_size=11)
        try:
            # processing/error remain square icon bubbles
            for mode in ("processing", "error"):
                w, h = b._canvas_size(mode, "")
                self.assertEqual(w, h)
                self.assertEqual(w, b.BODY + b.SHADOW * 2)

            # recording/locked use Variant B horizontal meter pill (same height)
            pw, ph = b._meter_pill_size()
            for mode in ("recording", "locked"):
                w, h = b._canvas_size(mode, "")
                self.assertEqual(w, pw + b.SHADOW * 2)
                self.assertEqual(h, ph + b.SHADOW * 2)
                self.assertGreater(w, h)

            # adding a live preview expands height above the meter pill
            pw_pre, ph_pre = b._canvas_size("recording", "", preview="你好世界")
            self.assertGreater(ph_pre, ph + b.SHADOW * 2)
            self.assertGreaterEqual(pw_pre, pw + b.SHADOW * 2)

            # text/done pills grow with text
            short_w, _ = b._canvas_size("text", "短")
            long_w, _ = b._canvas_size("text", "這是一段比較長的話用來測試")
            self.assertGreater(long_w, short_w)
        finally:
            b.destroy()

    def test_variant_b_meter_and_preview_glyphs_are_opaque(self):
        b = Bubble(font_size=11)
        try:
            for mode in ("recording", "locked"):
                w, h = b._canvas_size(mode, "", preview="語音 model 測試")
                body, rw, rh = b._render(
                    mode, "", 0.25, 0.0, w, h,
                    level=0.75, elapsed=12.0, preview="語音 model 測試")
                out = b._overlay_text(
                    body, mode, "", w, h, elapsed=12.0, preview="語音 model 測試")
                self.assertEqual((rw, rh), (w, h))
                touched = 0
                holes = 0
                for i in range(0, len(out), 4):
                    if (out[i] != body[i] or out[i + 1] != body[i + 1]
                            or out[i + 2] != body[i + 2]):
                        touched += 1
                        if out[i + 3] < 200:
                            holes += 1
                self.assertGreater(touched, 30)
                self.assertEqual(holes, 0)
        finally:
            b.destroy()

    def test_set_preview_ignores_non_recording_and_preserves_rec_start(self):
        b = Bubble(font_size=11)
        try:
            with mock.patch.object(bubble.USER32, "SetWindowPos", return_value=True), \
                    mock.patch.object(bubble.USER32, "ShowWindow", return_value=True):
                b.set_mode("text", text="ready")
                b.set_preview("ignored")
                self.assertEqual(b._preview_text, "")

                b.set_mode("locked")
                t0 = b._rec_start
                self.assertIsNotNone(t0)
                b.set_preview("一路講一路出")
                self.assertEqual(b._preview_text, "一路講一路出")
                self.assertEqual(b._rec_start, t0)
                b.hide()
                self.assertEqual(b._preview_text, "")
        finally:
            b.destroy()

    def test_set_mode_and_hide(self):
        b = Bubble(font_size=11)
        try:
            with mock.patch.object(bubble.USER32, "SetWindowPos", return_value=True), \
                    mock.patch.object(bubble.USER32, "ShowWindow", return_value=True):
                b.set_mode("recording")
                self.assertTrue(b._shown)
                self.assertEqual(b._mode, "recording")

                b.hide()
                self.assertFalse(b._shown)
        finally:
            b.destroy()


class BubbleConcurrencyTest(unittest.TestCase):
    """Thread-safe bubble state machine + snapshot rendering."""

    MODES = [
        ("text", "WhisperTrad ready · Whisper small"),
        ("recording", ""),
        ("done", "已貼入 · Whisper small"),
        ("error", ""),
    ]

    def test_rapid_mode_changes_render_consistent_snapshots(self):
        b = Bubble(font_size=11)
        try:
            text_dims, icon_dims = (90, 40), (50, 50)
            b._canvas_size = lambda mode, text, preview="": (
                icon_dims if mode in ("recording", "processing",
                                      "locked", "error") else text_dims)
            expected = {mt: b._canvas_size(*mt) for mt in self.MODES}
            observed = []
            exceptions = []
            lock = threading.Lock()

            def sink(snap):
                try:
                    body, w, h = b._render(
                        snap.mode, snap.text, snap.phase, snap.shake,
                        snap.cnv_w, snap.cnv_h)
                    with lock:
                        observed.append((snap.mode, snap.text,
                                         snap.cnv_w, snap.cnv_h, w, h))
                except Exception as e:
                    with lock:
                        exceptions.append(e)

            b._paint = sink

            def changer():
                try:
                    for _ in range(60):
                        mode, text = random.choice(self.MODES)
                        b.set_mode(mode, text=text)
                except Exception as e:
                    with lock:
                        exceptions.append(e)

            with mock.patch.object(bubble.USER32, "SetWindowPos",
                                   return_value=True), \
                    mock.patch.object(bubble.USER32, "ShowWindow",
                                      return_value=True):
                threads = [threading.Thread(target=changer, daemon=True)
                           for _ in range(3)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(10)
                b.destroy()
                time.sleep(0.2)

            self.assertEqual(exceptions, [])
            self.assertTrue(observed)
            for mode, text, cnv_w, cnv_h, w, h in observed:
                self.assertEqual((w, h), (cnv_w, cnv_h))
                self.assertEqual((cnv_w, cnv_h), expected[(mode, text)])
        finally:
            b.destroy()


if __name__ == "__main__":
    unittest.main()
