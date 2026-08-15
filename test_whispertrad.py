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
import time
import traceback
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import hotkey_decision  # noqa: E402
import settings as settings_mod  # noqa: E402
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
                # text was actually drawn into the pill...
                self.assertGreater(touched, 50)
                # ...and no glyph pixel lets the background show through
                self.assertEqual(holes, 0)
        finally:
            b.destroy()


class BubbleConcurrencyTest(unittest.TestCase):
    """Ticket 01: thread-safe bubble state machine + snapshot rendering.

    Concurrent set_mode threads race; a stub paint sink drains every rendered
    frame. The pre-fix bug handed the painter a cached static layer sized for
    one mode with canvas dimensions from another transition — asserting that
    every (mode, dims) pair matches a *single* set_mode call pins it.
    """

    MODES = [
        ("text", "WhisperTrad ready · Whisper small"),
        ("recording", ""),
        ("done", "已貼入 · Whisper small"),
        ("error", ""),
    ]

    def test_rapid_mode_changes_render_consistent_snapshots(self):
        import random
        b = whispertrad.Bubble(font_size=11)
        try:
            # Stub canvas sizing: real GDI DrawTextW serializes across threads
            # (~250ms a call in contention), which would dwarf the race under
            # test. The state machine + snapshot consistency is what's pinned
            # here; the GDI text path stays covered by the synchronous render
            # tests above. Text (pill) and icon (square) sizes differ so a
            # mode/dims mismatch would be caught.
            text_dims, icon_dims = (90, 40), (50, 50)
            b._canvas_size = lambda mode, text: (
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
                except Exception as e:  # the render path must never surface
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

            # The bubble window belongs to this (main) thread, which has no
            # message pump running while the workers run; a cross-thread
            # SetWindowPos/ShowWindow then blocks ~30s until Windows gives up.
            # Placement is not the state machine under test, so no-op it.
            from unittest import mock
            with mock.patch.object(whispertrad.USER32, "SetWindowPos",
                                   return_value=True), \
                    mock.patch.object(whispertrad.USER32, "ShowWindow",
                                      return_value=True):
                threads = [threading.Thread(target=changer, daemon=True)
                           for _ in range(3)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(10)
                # let any straggler anim thread notice the stop event
                b.destroy()
                time.sleep(0.2)

            self.assertEqual(exceptions, [])
            self.assertTrue(observed)
            for mode, text, cnv_w, cnv_h, w, h in observed:
                self.assertEqual((w, h), (cnv_w, cnv_h))
                # (mode, dims) always belong to one single transition
                self.assertEqual((cnv_w, cnv_h), expected[(mode, text)])
        finally:
            b.destroy()


class PauseQuitTest(unittest.TestCase):
    """Ticket 02 seams: hotkey pause guard + tray quit wiring."""

    def test_hotkey_allowed_true_when_not_paused(self):
        self.assertTrue(whispertrad.hotkey_allowed(False))

    def test_hotkey_allowed_false_when_paused(self):
        self.assertFalse(whispertrad.hotkey_allowed(True))


class FakeGesture:
    def __init__(self):
        self.downs = 0
        self.ups = 0

    def press_down(self):
        self.downs += 1

    def press_up(self):
        self.ups += 1


class FakeSession:
    def __init__(self):
        self.busy = False


class HotkeyAdapterTest(unittest.TestCase):
    """Ticket 02 wiring: handle_event cold-reads, decides, dispatches (no hook)."""

    VK_CTRL = 0x11
    VK_LWIN = 0x5B

    def setUp(self):
        self._orig_state = whispertrad._hotkey_state
        self._orig_settings = whispertrad.current_settings
        self._orig_notify = whispertrad.notify
        self._orig_gesture = whispertrad._gesture
        self._orig_session = whispertrad._session
        self._orig_paused = whispertrad._paused
        whispertrad._hotkey_state = {"ctrl": False, "alt": False,
                                     "shift": False, "win": False}
        whispertrad._paused = False
        self.gesture = FakeGesture()
        self.session = FakeSession()
        self.notified = []
        cfg = {"hotkey": dict(settings_mod.DEFAULTS["hotkey"])}
        whispertrad.current_settings = lambda: cfg
        whispertrad.notify = lambda msg, **kw: self.notified.append(msg)

    def tearDown(self):
        whispertrad._hotkey_state = self._orig_state
        whispertrad.current_settings = self._orig_settings
        whispertrad.notify = self._orig_notify
        whispertrad._gesture = self._orig_gesture
        whispertrad._session = self._orig_session
        whispertrad._paused = self._orig_paused

    def _wire(self, busy=False):
        self.session.busy = busy
        whispertrad._session = self.session
        whispertrad._gesture = self.gesture

    def test_full_chord_dispatches_press_down_and_swallows(self):
        self._wire()
        self.assertFalse(whispertrad.handle_event("down", self.VK_CTRL))
        self.assertTrue(whispertrad.handle_event("down", self.VK_LWIN))
        self.assertEqual(self.gesture.downs, 1)
        self.assertEqual(self.notified, [])

    def test_base_release_dispatches_press_up_not_swallowed(self):
        self._wire()
        whispertrad.handle_event("down", self.VK_LWIN)
        self.assertFalse(whispertrad.handle_event("up", self.VK_LWIN))
        self.assertEqual(self.gesture.ups, 1)

    def test_busy_swallow_notifies_and_never_gestures(self):
        self._wire(busy=True)
        whispertrad.handle_event("down", self.VK_CTRL)
        self.assertTrue(whispertrad.handle_event("down", self.VK_LWIN))
        self.assertEqual(self.gesture.downs, 0)
        self.assertEqual(self.notified, [hotkey_decision.BUSY_NOTIFY])

    def test_paused_mutes_without_gesture_or_notification(self):
        self._wire()
        whispertrad._paused = True
        self.assertFalse(whispertrad.handle_event("down", self.VK_LWIN))
        self.assertEqual(self.gesture.downs, 0)
        self.assertEqual(self.notified, [])

    def test_partial_chord_does_not_swallow(self):
        self._wire()
        self.assertFalse(whispertrad.handle_event("down", self.VK_LWIN))
        self.assertEqual(self.gesture.downs, 0)

    def test_adapter_owns_modifier_state_between_events(self):
        self._wire()
        whispertrad.handle_event("down", self.VK_CTRL)
        self.assertTrue(whispertrad._hotkey_state["ctrl"])
        whispertrad.handle_event("up", self.VK_CTRL)
        self.assertFalse(whispertrad._hotkey_state["ctrl"])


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

    def test_log_appends_timestamped_line(self):
        from unittest import mock
        log_path = os.path.join(self._tmp.name, "app.log")
        with mock.patch("whispertrad.paths.log_path", return_value=log_path):
            whispertrad.log("diagnostic line")
        with open(log_path, "r", encoding="utf-8") as f:
            content = f.read()
        # log() prefixes each line with an HH:MM:SS timestamp
        self.assertRegex(content, r"^\d{2}:\d{2}:\d{2} diagnostic line\n$")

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