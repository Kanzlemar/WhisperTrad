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


class StartupOrderTest(unittest.TestCase):
    """Regression: main() ran the model warmup synchronously BEFORE the tray
    icon existed, so a slow CUDA load (40s+ for large-v2) left the app
    invisible — no tray, no bubble, no hotkey — and users relaunched, each
    relaunch force-killing the in-flight load via the launcher's kill step.
    The tray must be up before warmup starts, and warmup must never block
    the message pump."""

    def test_tray_up_before_warmup_and_pump_free_during_load(self):
        from unittest import mock

        import config_store

        events = []
        release = threading.Event()

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log_path = os.path.join(tmp.name, "app.log")
        settings_path = os.path.join(tmp.name, "settings.json")

        def fake_start_tray():
            events.append("tray")

        def fake_warmup_models():
            events.append("warmup_start")
            release.wait(5)
            events.append("warmup_done")

        class FakeBubble:
            def __init__(self, font_size=11):
                events.append("bubble")

            def show(self, *args, **kwargs):
                pass

            def destroy(self):
                pass

        def fake_get_message(lpmsg, hwnd, wmin, wmax):
            events.append("pump")
            return 0

        created_threads = []
        real_thread = threading.Thread

        def recording_thread(*args, **kwargs):
            t = real_thread(*args, **kwargs)
            created_threads.append(t)
            return t

        names = ("_bubble", "_transcriber", "_session", "_gesture",
                 "_controller", "_cfg_store", "_hook_cb_ref",
                 "_main_thread_id", "_tray_icon")
        saved = {n: getattr(whispertrad, n) for n in names}

        def restore():
            for n, v in saved.items():
                setattr(whispertrad, n, v)
            config_store.reset()

        self.addCleanup(restore)
        saved_hooks = (sys.excepthook, threading.excepthook)

        def restore_hooks():
            sys.excepthook, threading.excepthook = saved_hooks

        self.addCleanup(restore_hooks)

        try:
            with mock.patch.object(whispertrad.paths, "log_path",
                                   return_value=log_path), \
                    mock.patch.object(whispertrad.paths, "settings_file",
                                      return_value=settings_path), \
                    mock.patch.object(whispertrad.instance, "SingleInstance",
                                      _FakeInstanceSeam), \
                    mock.patch.object(whispertrad, "_start_tray",
                                      fake_start_tray), \
                    mock.patch.object(whispertrad, "_warmup_models",
                                      fake_warmup_models), \
                    mock.patch.object(whispertrad, "Bubble", FakeBubble), \
                    mock.patch.object(whispertrad.USER32, "SetWindowsHookExW",
                                      return_value=1), \
                    mock.patch.object(whispertrad.USER32, "GetMessageW",
                                      side_effect=fake_get_message), \
                    mock.patch.object(whispertrad.USER32,
                                      "UnhookWindowsHookEx",
                                      return_value=True), \
                    mock.patch.object(whispertrad.threading, "Thread",
                                      side_effect=recording_thread):
                saved_stdio = (sys.stdout, sys.stderr)
                try:
                    whispertrad.main()
                finally:
                    # main() points stdio at open app.log handles; close them
                    # so the temp dir is deletable at cleanup.
                    for stream in (sys.stdout, sys.stderr):
                        try:
                            stream.close()
                        except Exception:
                            pass
                    sys.stdout, sys.stderr = saved_stdio
        finally:
            # whatever order ran, unblock the warmup thread and let it land
            # its final event before the assertions read `events`
            release.set()
            for t in created_threads:
                if t is not threading.current_thread():
                    t.join(5)

        self.assertIn("warmup_done", events)
        # tray visible before the model load begins...
        self.assertLess(events.index("tray"), events.index("warmup_start"),
                        "tray must appear before warmup starts")
        # ...and the pump reaches its loop while the model is still loading
        self.assertLess(events.index("pump"), events.index("warmup_done"),
                        "message pump must not wait for warmup")


class _FakeInstanceSeam:
    """Stands in for instance.SingleInstance inside main()'s guard.

    ``acquire_result`` is a class attribute so each test can pin the outcome
    (True = free environment wins, False = duplicate detected) via a subclass.
    """

    last = None
    acquire_result = True

    def __init__(self, mutex_name=None, event_name=None):
        self.acquires = 0
        self.signals = 0
        self.callback = None
        _FakeInstanceSeam.last = self

    def acquire(self):
        self.acquires += 1
        return self.acquire_result

    def signal_alive(self):
        self.signals += 1

    def on_signal(self, callback):
        self.callback = callback


class DuplicateLaunchTest(unittest.TestCase):
    """Ticket 02: a duplicate launch must exit before it can do damage.

    The entry point checks the instance seam first thing — before the
    settings store opens and before any transcriber/warmup work — and on
    duplication signals the live instance and exits silently. The live
    instance answers with the already-running bubble through notify().
    """

    def run_main_with_seam(self, extra_patches=None, acquire_result=True):
        """Run whispertrad.main() with the instance seam faked plus caller
        patches; cleans up globals the way StartupOrderTest does.
        """
        from unittest import mock

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        names = ("_bubble", "_transcriber", "_session", "_gesture",
                 "_controller", "_cfg_store", "_hook_cb_ref",
                 "_main_thread_id", "_tray_icon")
        saved_globals = {n: getattr(whispertrad, n) for n in names}

        def restore():
            for n, v in saved_globals.items():
                setattr(whispertrad, n, v)
            whispertrad.config_store.reset()

        self.addCleanup(restore)

        saved_hooks = (sys.excepthook, threading.excepthook)

        def restore_hooks():
            sys.excepthook, threading.excepthook = saved_hooks

        self.addCleanup(restore_hooks)

        seam_cls = type("SeamUnderTest", (_FakeInstanceSeam,),
                        {"acquire_result": acquire_result})
        base_patches = [
            mock.patch.object(whispertrad.instance, "SingleInstance",
                              seam_cls),
            mock.patch.object(whispertrad.paths, "log_path",
                              return_value=os.path.join(tmp.name, "app.log")),
            mock.patch.object(whispertrad.paths, "settings_file",
                              return_value=os.path.join(tmp.name,
                                                        "settings.json")),
            mock.patch.object(whispertrad.settings_mod, "backend_label",
                              lambda cfg: "Fake Backend"),
            mock.patch.object(whispertrad, "_start_tray", lambda: None),
            mock.patch.object(whispertrad, "_warmup_models", lambda: None),
        ]
        patches = base_patches + list(extra_patches or [])
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        try:
            whispertrad.main()
        finally:
            # main() points stdio at open app.log handles; close them so the
            # temp dir is deletable at cleanup.
            for stream in (sys.stdout, sys.stderr):
                try:
                    stream.close()
                except Exception:
                    pass

    def test_duplicate_exits_before_store_and_transcriber(self):
        from unittest import mock

        def forbidden_store(*a, **k):
            raise AssertionError("config store opened in a duplicate launch")

        class ForbiddenTranscriber:
            def __init__(self, *a, **k):
                raise AssertionError("transcriber built in a duplicate launch")

        self.run_main_with_seam(acquire_result=False, extra_patches=[
            mock.patch.object(whispertrad.config_store, "start",
                              side_effect=forbidden_store),
            mock.patch.object(whispertrad, "Transcriber",
                              ForbiddenTranscriber),
        ])

        seam = _FakeInstanceSeam.last
        self.assertEqual(seam.acquires, 1)
        # duplicate: ping the live instance, listen for nothing, exit silent
        self.assertEqual(seam.signals, 1)
        self.assertIsNone(seam.callback)

    def test_free_environment_acquires_and_registers_ping_callback(self):
        from unittest import mock

        notified = []

        class FakeBubble:
            def __init__(self, font_size=11):
                pass

            def destroy(self):
                pass

        def fake_get_message(lpmsg, hwnd, wmin, wmax):
            return 0

        self.run_main_with_seam(extra_patches=[
            mock.patch.object(whispertrad, "Bubble", FakeBubble),
            mock.patch.object(whispertrad.USER32, "SetWindowsHookExW",
                              return_value=1),
            mock.patch.object(whispertrad.USER32, "GetMessageW",
                              side_effect=fake_get_message),
            mock.patch.object(whispertrad.USER32, "UnhookWindowsHookEx",
                              return_value=True),
            mock.patch.object(whispertrad, "notify",
                              lambda msg, **k: notified.append(msg)),
        ])

        seam = _FakeInstanceSeam.last
        self.assertEqual(seam.acquires, 1)
        self.assertEqual(seam.signals, 0)
        # the winner listens: a later duplicate's ping reaches notify()
        self.assertIsNotNone(seam.callback)
        seam.callback()
        self.assertTrue(any("已經喺度行緊" in m for m in notified))


class TruthfulStartupStatusTest(unittest.TestCase):
    """Ticket 01: startup tells the truth end-to-end.

    The banner names the live settings.json (dev vs injected root each log
    their own); the opening bubble claims loading, never ready; warmup
    completion emits exactly one 模型就緒 notice carrying the backend label
    and elapsed seconds; a failed preload emits its own notice while still
    logging the traceback.
    """

    def make_warmup_env(self, warmup):
        """Patch the seams _warmup_models reads; returns (notify, log)."""
        from unittest import mock

        notified, logged = [], []

        fake_transcriber = type("T", (), {"warmup": staticmethod(warmup)})
        patches = [
            mock.patch.object(whispertrad, "_transcriber",
                              fake_transcriber()),
            mock.patch.object(whispertrad, "current_settings", lambda: {}),
            mock.patch.object(whispertrad.settings_mod, "backend_label",
                              lambda cfg: "Fake Backend"),
            mock.patch.object(whispertrad, "notify",
                              lambda msg, **k: notified.append(msg)),
            mock.patch.object(whispertrad, "log",
                              lambda msg: logged.append(msg)),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return notified, logged

    def test_warmup_success_emits_one_ready_notice_with_duration(self):
        import re

        def fast_warmup(settings):
            time.sleep(0.05)

        notified, _ = self.make_warmup_env(fast_warmup)
        whispertrad._warmup_models()

        ready = [m for m in notified if "模型就緒" in m]
        self.assertEqual(len(ready), 1,
                         "exactly one ready notice must fire")
        self.assertIn("Fake Backend", ready[0])
        self.assertRegex(ready[0], r"模型就緒 · Fake Backend · \d+(\.\d+)?秒")

    def test_warmup_failure_emits_notice_and_still_logs_traceback(self):
        def broken_warmup(settings):
            raise RuntimeError("cuda exploded")

        notified, logged = self.make_warmup_env(broken_warmup)
        whispertrad._warmup_models()

        failures = [m for m in notified if "模型就緒" in m]
        self.assertEqual(failures, [],
                         "a failed preload must not emit the ready notice")
        fails = [m for m in notified if "預載失敗" in m]
        self.assertEqual(len(fails), 1, "failure must be visibly notified")
        # existing fallback behaviour: the traceback stays in the log
        self.assertTrue(any("Traceback" in m for m in logged),
                        "failure must still log the traceback")
        self.assertTrue(any("cuda exploded" in m for m in logged))

    def test_banner_logs_the_live_settings_path(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        content = self.run_main_capture_log(tmp)
        # the injected root's settings.json is the one named in the banner
        self.assertIn(os.path.abspath(
            os.path.join(tmp.name, "settings.json")), content)

    def run_main_capture_log(self, tmp):
        """Boot main() with the injected root at tmp; return the app.log text."""
        from unittest import mock

        log_path = os.path.join(tmp.name, "app.log")
        settings_path = os.path.join(tmp.name, "settings.json")

        class FakeBubble:
            def __init__(self, font_size=11):
                pass

            def destroy(self):
                pass

        def fake_get_message(lpmsg, hwnd, wmin, wmax):
            return 0

        names = ("_bubble", "_transcriber", "_session", "_gesture",
                 "_controller", "_cfg_store", "_hook_cb_ref",
                 "_main_thread_id", "_tray_icon")
        saved_globals = {n: getattr(whispertrad, n) for n in names}

        def restore():
            for n, v in saved_globals.items():
                setattr(whispertrad, n, v)
            whispertrad.config_store.reset()

        self.addCleanup(restore)

        with mock.patch.object(whispertrad.paths, "log_path",
                               return_value=log_path), \
                mock.patch.object(whispertrad.paths, "settings_file",
                                  return_value=settings_path), \
                mock.patch.object(whispertrad.instance, "SingleInstance",
                                  _FakeInstanceSeam), \
                mock.patch.object(whispertrad, "_start_tray", lambda: None), \
                mock.patch.object(whispertrad, "_warmup_models",
                                  lambda: None), \
                mock.patch.object(whispertrad, "Bubble", FakeBubble), \
                mock.patch.object(whispertrad.USER32, "SetWindowsHookExW",
                                  return_value=1), \
                mock.patch.object(whispertrad.USER32, "GetMessageW",
                                  side_effect=fake_get_message), \
                mock.patch.object(whispertrad.USER32, "UnhookWindowsHookEx",
                                  return_value=True):
            try:
                whispertrad.main()
            finally:
                for stream in (sys.stdout, sys.stderr):
                    try:
                        stream.close()
                    except Exception:
                        pass

        with open(log_path, "r", encoding="utf-8") as f:
            return f.read()

    def test_banner_says_dev_when_no_build_stamp_exists(self):
        import build_stamp
        from unittest import mock

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # the injected user root has no build.json -> dev wording
        with mock.patch.object(
                whispertrad.paths, "build_stamp_file",
                return_value=os.path.join(tmp.name, "build.json")):
            content = self.run_main_capture_log(tmp)
        self.assertRegex(content, r"(?m)^..:..:.. dev run \(no build stamp\)$")

    def test_banner_includes_stamp_hash_and_date_when_present(self):
        import json as _json
        from unittest import mock

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        stamp_path = os.path.join(tmp.name, "build.json")
        with open(stamp_path, "w", encoding="utf-8") as f:
            _json.dump({"commit": "ab12cd3",
                        "built_utc": "2026-08-21T21:34:56Z"}, f)
        with mock.patch.object(whispertrad.paths, "build_stamp_file",
                               return_value=stamp_path):
            content = self.run_main_capture_log(tmp)
        self.assertIn("build ab12cd3 @ 2026-08-21T21:34:56Z", content)

    def test_corrupt_stamp_does_not_block_boot(self):
        import json as _json
        from unittest import mock

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        stamp_path = os.path.join(tmp.name, "build.json")
        with open(stamp_path, "w", encoding="utf-8") as f:
            f.write("{{{not json")
        with mock.patch.object(whispertrad.paths, "build_stamp_file",
                               return_value=stamp_path):
            content = self.run_main_capture_log(tmp)
        self.assertIn("dev run (no build stamp)", content)

    def test_opening_bubble_is_a_loading_state_not_a_ready_claim(self):
        from unittest import mock

        notified = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        class FakeBubble:
            def __init__(self, font_size=11):
                pass

            def destroy(self):
                pass

        def fake_get_message(lpmsg, hwnd, wmin, wmax):
            return 0

        names = ("_bubble", "_transcriber", "_session", "_gesture",
                 "_controller", "_cfg_store", "_hook_cb_ref",
                 "_main_thread_id", "_tray_icon")
        saved_globals = {n: getattr(whispertrad, n) for n in names}

        def restore():
            for n, v in saved_globals.items():
                setattr(whispertrad, n, v)
            whispertrad.config_store.reset()

        self.addCleanup(restore)

        with mock.patch.object(whispertrad.paths, "log_path",
                               return_value=os.path.join(tmp.name,
                                                         "app.log")), \
                mock.patch.object(whispertrad.paths, "settings_file",
                                  return_value=os.path.join(
                                      tmp.name, "settings.json")), \
                mock.patch.object(whispertrad.instance, "SingleInstance",
                                  _FakeInstanceSeam), \
                mock.patch.object(whispertrad.settings_mod, "backend_label",
                                  lambda cfg: "Fake Backend"), \
                mock.patch.object(whispertrad, "_start_tray", lambda: None), \
                mock.patch.object(whispertrad, "_warmup_models",
                                  lambda: None), \
                mock.patch.object(whispertrad, "Bubble", FakeBubble), \
                mock.patch.object(whispertrad.USER32, "SetWindowsHookExW",
                                  return_value=1), \
                mock.patch.object(whispertrad.USER32, "GetMessageW",
                                  side_effect=fake_get_message), \
                mock.patch.object(whispertrad.USER32, "UnhookWindowsHookEx",
                                  return_value=True), \
                mock.patch.object(whispertrad, "notify",
                                  lambda msg, **k: notified.append(msg)):
            try:
                whispertrad.main()
            finally:
                for stream in (sys.stdout, sys.stderr):
                    try:
                        stream.close()
                    except Exception:
                        pass

        self.assertTrue(notified, "an opening status must be shown")
        opening = notified[0]
        self.assertIn("載入模型中", opening)
        self.assertIn("Fake Backend", opening)
        # the old lie: claiming readiness before the model exists
        self.assertNotIn("ready", opening.lower())
        self.assertNotIn("就緒", opening)


if __name__ == "__main__":
    unittest.main()