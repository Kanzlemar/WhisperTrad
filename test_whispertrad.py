# Integration tests for whispertrad.py composition root.
import ctypes
import io
import os
import queue
import sys
import tempfile
import threading
import time
import traceback
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bubble  # noqa: E402
import settings as settings_mod  # noqa: E402
import whispertrad  # noqa: E402


class BubbleReexportTest(unittest.TestCase):
    def test_bubble_reexported(self):
        self.assertIs(whispertrad.Bubble, bubble.Bubble)
        self.assertIs(whispertrad._bubble_position, bubble.bubble_position)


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
        # log() prefixes each line with an HH:MM:SS.mmm timestamp: latency work
        # needs sub-second resolution or a slow press is unmeasurable.
        self.assertRegex(content, r"^\d{2}:\d{2}:\d{2}\.\d{3} diagnostic line\n$")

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


class LogRotationTest(unittest.TestCase):
    """Ticket 01: the log must not grow across app versions forever."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.log_path = os.path.join(self._tmp.name, "app.log")

    def _write(self, path, size):
        with open(path, "w", encoding="utf-8") as f:
            f.write("x" * size)

    def test_undersized_log_is_left_alone(self):
        self._write(self.log_path, 10)
        self.assertFalse(whispertrad.rotate_log(self.log_path, max_bytes=100))
        self.assertTrue(os.path.exists(self.log_path))
        self.assertFalse(os.path.exists(self.log_path + ".1"))

    def test_oversized_log_moves_to_one_previous_file(self):
        self._write(self.log_path, 500)
        self.assertTrue(whispertrad.rotate_log(self.log_path, max_bytes=100))
        self.assertFalse(os.path.exists(self.log_path))
        with open(self.log_path + ".1", "r", encoding="utf-8") as f:
            self.assertEqual(len(f.read()), 500)

    def test_rotation_keeps_exactly_one_previous_file(self):
        self._write(self.log_path + ".1", 7)
        self._write(self.log_path, 500)
        self.assertTrue(whispertrad.rotate_log(self.log_path, max_bytes=100))
        with open(self.log_path + ".1", "r", encoding="utf-8") as f:
            self.assertEqual(len(f.read()), 500)  # replaced, not appended
        self.assertEqual(
            [n for n in os.listdir(self._tmp.name) if n.startswith("app.log")],
            ["app.log.1"])

    def test_missing_log_is_not_an_error(self):
        self.assertFalse(whispertrad.rotate_log(self.log_path, max_bytes=100))


class HookWatchTest(unittest.TestCase):
    """ADR-0007: a hook callback long enough for Windows to drop it must shout."""

    def test_short_callback_stays_silent(self):
        from unittest import mock
        lines, notes = [], []
        with mock.patch.object(whispertrad, "log", lines.append), \
             mock.patch.object(whispertrad, "notify",
                               lambda msg, **kw: notes.append(msg)):
            self.assertFalse(whispertrad.hook_watch(0.2))
        self.assertEqual(lines, [])
        self.assertEqual(notes, [])

    def test_long_callback_warns_without_blocking_the_hook(self):
        from unittest import mock
        lines, notes = [], []
        with mock.patch.object(whispertrad, "log", lines.append), \
             mock.patch.object(whispertrad, "notify",
                               lambda msg, **kw: notes.append(msg)):
            self.assertTrue(whispertrad.hook_watch(3.0))
            for _ in range(200):
                if lines and notes:
                    break
                time.sleep(0.01)
        self.assertTrue(any("hook blocked" in line for line in lines))
        self.assertEqual(len(notes), 1)


class MicDiagnosisTest(unittest.TestCase):
    """Ticket 01: the tray diagnostic is a one-shot, off-thread measurement."""

    def test_diagnosis_logs_every_row_and_notifies_once(self):
        from unittest import mock
        lines, notes = [], []
        rows = [{"index": 0, "name": "Mic", "hostapi": "MME", "rate": 48000,
                 "ms": 12.0, "error": None},
                {"index": 2, "name": "Mic", "hostapi": "Windows WASAPI",
                 "rate": 44100, "ms": 9.0, "error": None}]
        with mock.patch.object(
                whispertrad, "current_settings",
                return_value={"recording": {"device": "Mic",
                                            "sample_rate": 16000}}), \
             mock.patch.object(whispertrad.audio_io, "diagnose_open_times",
                               return_value=(3.0, rows)), \
             mock.patch.object(whispertrad, "log", lines.append), \
             mock.patch.object(whispertrad, "notify",
                               lambda msg, **kw: notes.append(msg)):
            whispertrad.diagnose_mic()
            for _ in range(200):        # the worker is a real thread
                if notes:
                    break
                time.sleep(0.01)
        self.assertEqual(len(notes), 1)
        self.assertIn("MIC DIAG", notes[0])
        logged = [line for line in lines if "MIC DIAG" in line]
        self.assertEqual(len(logged), 2)
        self.assertTrue(any("WASAPI" in line for line in logged))

    def test_diagnosis_failure_is_visible_not_raised(self):
        from unittest import mock
        notes = []
        with mock.patch.object(whispertrad, "current_settings",
                               side_effect=RuntimeError("no store")), \
             mock.patch.object(whispertrad, "log", lambda msg: None), \
             mock.patch.object(whispertrad, "notify",
                               lambda msg, **kw: notes.append(msg)):
            whispertrad.diagnose_mic()
            for _ in range(200):
                if notes:
                    break
                time.sleep(0.01)
        self.assertEqual(len(notes), 1)
        self.assertIn("診斷失敗", notes[0])


class StartTrayMissingDepsTest(unittest.TestCase):
    """Regression: _start_tray() swallowed a missing pystray/PIL silently, so
    a launch under an interpreter without them (e.g. Python 3.14 instead of
    the bat-pinned 3.10) ran with the hotkey working but NO tray icon — the
    only entry into Settings — and app.log said nothing about why."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.log_path = os.path.join(self._tmp.name, "app.log")

    def _start_tray_without(self, **missing):
        from unittest import mock
        with mock.patch.dict(sys.modules, missing), \
             mock.patch("whispertrad.paths.log_path",
                        return_value=self.log_path):
            whispertrad._start_tray()

    def _log_content(self):
        with open(self.log_path, "r", encoding="utf-8") as f:
            return f.read()

    def test_missing_pystray_is_logged_not_silent(self):
        self._start_tray_without(pystray=None)
        content = self._log_content()
        self.assertIn("tray init failed", content)
        self.assertIn("pystray", content)

    def test_missing_pil_is_logged_not_silent(self):
        self._start_tray_without(PIL=None)
        content = self._log_content()
        self.assertIn("tray init failed", content)
        self.assertIn("PIL", content)


class PystrayMessageFilterPatchTest(unittest.TestCase):
    """Regression: ChangeWindowMessageFilterEx raising WinError 5 across a
    UIPI boundary killed the whole pystray tray thread (no icon, no Settings).
    Only that exact denial may be swallowed; other errors must propagate."""

    def test_winerror_5_is_swallowed_and_logged(self):
        def denied(hwnd, message, action, change_filter):
            e = PermissionError(13, "存取被拒。")
            e.winerror = 5
            raise e

        fake_win32 = types.SimpleNamespace(
            ChangeWindowMessageFilterEx=denied)
        logged = []
        with mock.patch.object(whispertrad, "log", logged.append):
            self.assertTrue(
                whispertrad._patch_pystray_message_filter(fake_win32))
            result = fake_win32.ChangeWindowMessageFilterEx(
                1234, 0x0312, 0, None)
        self.assertTrue(result)
        self.assertEqual(len(logged), 1)
        self.assertIn("WinError 5", logged[0])

    def test_other_oserror_propagates(self):
        def raise_87(hwnd, message, action, change_filter):
            e = OSError(87, "invalid parameter")
            e.winerror = 87
            raise e

        fake_win32 = types.SimpleNamespace(
            ChangeWindowMessageFilterEx=raise_87)
        with mock.patch.object(whispertrad, "log", lambda m: None):
            self.assertTrue(
                whispertrad._patch_pystray_message_filter(fake_win32))
            with self.assertRaises(OSError) as cm:
                fake_win32.ChangeWindowMessageFilterEx(1, 2, 3, None)
        self.assertEqual(cm.exception.winerror, 87)

    def test_other_exception_propagates(self):
        def boom(hwnd, message, action, change_filter):
            raise RuntimeError("boom")

        fake_win32 = types.SimpleNamespace(ChangeWindowMessageFilterEx=boom)
        with mock.patch.object(whispertrad, "log", lambda m: None):
            self.assertTrue(
                whispertrad._patch_pystray_message_filter(fake_win32))
            with self.assertRaises(RuntimeError):
                fake_win32.ChangeWindowMessageFilterEx(1, 2, 3, None)

    def test_patch_is_idempotent(self):
        def ok(hwnd, message, action, change_filter):
            return 1

        fake_win32 = types.SimpleNamespace(
            ChangeWindowMessageFilterEx=ok)
        self.assertTrue(whispertrad._patch_pystray_message_filter(fake_win32))
        wrapper = fake_win32.ChangeWindowMessageFilterEx
        self.assertFalse(
            whispertrad._patch_pystray_message_filter(fake_win32))
        self.assertIs(fake_win32.ChangeWindowMessageFilterEx, wrapper)

    def test_missing_attribute_returns_false(self):
        fake_win32 = types.SimpleNamespace()
        self.assertFalse(
            whispertrad._patch_pystray_message_filter(fake_win32))

    def test_start_tray_patches_before_starting_tray_thread(self):
        events = []
        started = threading.Event()

        class FakeIcon:
            def __init__(self, *args, **kwargs):
                pass

            def run(self):
                events.append("thread")
                started.set()

        fake_pystray = types.SimpleNamespace(
            Menu=lambda *a, **k: object(),
            MenuItem=lambda *a, **k: object(),
            Icon=FakeIcon)
        fake_pil = types.SimpleNamespace(Image=object(), ImageDraw=object())
        fake_app_icon = types.SimpleNamespace(
            is_light_taskbar=lambda: False,
            render_tray_icon=lambda state, size, light_taskbar: object())

        def fake_patch():
            events.append("patch")
            return True

        saved_icons = whispertrad._tray_icons
        saved_icon = whispertrad._tray_icon
        self.addCleanup(setattr, whispertrad, "_tray_icons", saved_icons)
        self.addCleanup(setattr, whispertrad, "_tray_icon", saved_icon)
        with mock.patch.dict(sys.modules, {
                "pystray": fake_pystray,
                "PIL": fake_pil,
                "app_icon": fake_app_icon}), \
                mock.patch.object(whispertrad, "_patch_pystray_message_filter",
                                  fake_patch), \
                mock.patch.object(whispertrad, "current_settings",
                                  lambda: {}), \
                mock.patch.object(whispertrad.model_resolution,
                                  "backend_label", lambda cfg: "Fake"):
            whispertrad._start_tray()
        self.assertTrue(started.wait(2), "tray thread should have started")
        self.assertIn("patch", events)
        self.assertLess(events.index("patch"), events.index("thread"))


class LowIntegrityWarningTest(unittest.TestCase):
    """Regression: a Low-integrity exe (inherited sandbox ACL) is blocked by
    UIPI from the tray icon and the Ctrl+Win hotkey; startup must say so."""

    def test_low_integrity_logs_warning_and_returns_true(self):
        logged = []
        with mock.patch.object(whispertrad, "log", logged.append):
            result = whispertrad._warn_if_low_integrity(0x1000)
        self.assertTrue(result)
        self.assertEqual(len(logged), 1)
        self.assertIn("WARNING", logged[0])
        self.assertIn("low integrity", logged[0])
        self.assertIn("0x1000", logged[0])

    def test_medium_high_and_none_are_silent(self):
        for rid in (0x2000, 0x3000, None):
            with self.subTest(rid=rid):
                logged = []
                with mock.patch.object(whispertrad, "_process_integrity_rid",
                                       return_value=None), \
                     mock.patch.object(whispertrad, "log", logged.append):
                    result = whispertrad._warn_if_low_integrity(rid)
                self.assertFalse(result)
                self.assertEqual(logged, [])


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

        names = ("_bubble", "_transcriber", "_session",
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
                    mock.patch.object(whispertrad, "open_onboarding_gui",
                                      lambda: None), \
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


def boot_main_in_sandbox(testcase, tmp, extra_patches=None,
                         acquire_result=True):
    """Boot whispertrad.main() against an injected user root with every
    desktop and model surface faked (the shared patched-main harness).

    Restores whispertrad globals, excepthooks and every patch afterwards;
    closes the stdio handles main() leaves open so ``tmp`` stays deletable.
    Returns the app.log text produced by the run. Caller patches (applied
    before main() runs) can override any default or add sentinels.
    """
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

    names = ("_bubble", "_transcriber", "_session",
             "_controller", "_cfg_store", "_hook_cb_ref",
             "_main_thread_id", "_tray_icon")
    saved_globals = {n: getattr(whispertrad, n) for n in names}

    def restore():
        for n, v in saved_globals.items():
            setattr(whispertrad, n, v)
        whispertrad.config_store.reset()

    testcase.addCleanup(restore)

    saved_hooks = (sys.excepthook, threading.excepthook)

    def restore_hooks():
        sys.excepthook, threading.excepthook = saved_hooks

    testcase.addCleanup(restore_hooks)

    seam_cls = type("SeamUnderTest", (_FakeInstanceSeam,),
                    {"acquire_result": acquire_result})
    patches = [
        mock.patch.object(whispertrad.instance, "SingleInstance", seam_cls),
        mock.patch.object(whispertrad.paths, "log_path",
                          return_value=log_path),
        mock.patch.object(whispertrad.paths, "settings_file",
                          return_value=settings_path),
        mock.patch.object(whispertrad.model_resolution, "backend_label",
                          lambda cfg: "Fake Backend"),
        mock.patch.object(whispertrad, "_start_tray", lambda: None),
        mock.patch.object(whispertrad, "_warmup_models", lambda: None),
        mock.patch.object(whispertrad, "open_onboarding_gui", lambda: None),
        mock.patch.object(whispertrad, "Bubble", FakeBubble),
        mock.patch.object(whispertrad.USER32, "SetWindowsHookExW",
                          return_value=1),
        mock.patch.object(whispertrad.USER32, "GetMessageW",
                          side_effect=fake_get_message),
        mock.patch.object(whispertrad.USER32, "UnhookWindowsHookEx",
                          return_value=True),
    ] + list(extra_patches or [])
    for p in patches:
        p.start()
        testcase.addCleanup(p.stop)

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

    try:
        with open(log_path, "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


class DuplicateLaunchTest(unittest.TestCase):
    """Ticket 02: a duplicate launch must exit before it can do damage.

    The entry point checks the instance seam first thing — before the
    settings store opens and before any transcriber/warmup work — and on
    duplication signals the live instance and exits silently. The live
    instance answers with the already-running bubble through notify().
    """

    def run_main_with_seam(self, extra_patches=None, acquire_result=True):
        """Run main() with the instance seam faked; returns the app.log text."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return boot_main_in_sandbox(self, tmp,
                                    extra_patches=extra_patches,
                                    acquire_result=acquire_result)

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
            mock.patch.object(whispertrad.model_resolution, "backend_label",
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

        from unittest import mock
        # a model IS installed here; the load itself blew up
        with mock.patch.object(whispertrad.model_resolution, "has_local_model",
                               return_value=True):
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

    def test_no_model_installed_prompts_download_page(self):
        """No bundled models any more: a fresh install with zero local models
        must point the user at 模型管理, not scold them with 預載失敗."""
        def broken_warmup(settings):
            raise RuntimeError("nothing to load")

        from unittest import mock
        with mock.patch.object(whispertrad.model_resolution, "has_local_model",
                               return_value=False):
            notified, logged = self.make_warmup_env(broken_warmup)
            whispertrad._warmup_models()

        self.assertEqual([m for m in notified if "預載失敗" in m], [],
                         "an empty install is not a preload failure")
        hints = [m for m in notified if "模型管理" in m]
        self.assertEqual(len(hints), 1,
                         "the notice must point at Settings → 模型管理")
        self.assertTrue(any("Traceback" in m for m in logged))

    def test_banner_logs_the_live_settings_path(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        content = self.run_main_capture_log(tmp)
        # the injected root's settings.json is the one named in the banner
        self.assertIn(os.path.abspath(
            os.path.join(tmp.name, "settings.json")), content)

    def run_main_capture_log(self, tmp):
        """Boot main() with the injected root at tmp; return the app.log text."""
        return boot_main_in_sandbox(self, tmp)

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
        self.assertRegex(content, r"(?m)^..:..:..\.\d{3} dev run \(no build stamp\)$")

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
        boot_main_in_sandbox(self, tmp, extra_patches=[
            mock.patch.object(whispertrad, "notify",
                              lambda msg, **k: notified.append(msg)),
        ])

        self.assertTrue(notified, "an opening status must be shown")
        opening = notified[0]
        self.assertIn("載入模型中", opening)
        self.assertIn("Fake Backend", opening)
        # the old lie: claiming readiness before the model exists
        self.assertNotIn("ready", opening.lower())
        self.assertNotIn("就緒", opening)


class OnboardingStartupTriggerTest(unittest.TestCase):
    """Ticket 03: first-run startup opens the wizard once, off the main thread,
    and only while onboarding is still incomplete."""

    def test_incomplete_onboarding_opens_wizard_once_without_blocking_pump(
            self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        calls = []
        events = []
        started = threading.Event()
        release = threading.Event()

        def fake_open():
            calls.append(1)
            events.append("open")
            started.set()
            release.wait(10)

        def fake_get_message(lpmsg, hwnd, wmin, wmax):
            events.append("pump")
            return 0

        t0 = time.perf_counter()
        try:
            boot_main_in_sandbox(self, tmp, extra_patches=[
                mock.patch.object(whispertrad, "open_onboarding_gui",
                                  fake_open),
                mock.patch.object(whispertrad.USER32, "GetMessageW",
                                  side_effect=fake_get_message),
            ])
            elapsed = time.perf_counter() - t0
            self.assertTrue(started.wait(2),
                            "onboarding-open thread did not run")
            self.assertEqual(calls, [1])
            self.assertIn("pump", events)
            self.assertLess(elapsed, 2.0,
                            "main() must not wait for the onboarding GUI")
        finally:
            release.set()
        for t in threading.enumerate():
            if t.name == "onboarding-open":
                t.join(2)

    def test_completed_onboarding_skips_wizard_on_startup(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg_path = os.path.join(tmp.name, "settings.json")
        cfg = settings_mod.load_settings(cfg_path)
        cfg["general"]["onboarding_completed"] = True
        settings_mod.save_settings(cfg_path, cfg)
        calls = []
        boot_main_in_sandbox(self, tmp, extra_patches=[
            mock.patch.object(whispertrad, "open_onboarding_gui",
                              lambda: calls.append(1)),
        ])
        time.sleep(0.05)
        self.assertEqual(calls, [])

    def test_maybe_open_onboarding_runs_launcher_on_daemon_thread(self):
        started = threading.Event()
        release = threading.Event()
        threads = []

        def launcher():
            threads.append(threading.current_thread())
            started.set()
            release.wait(5)

        try:
            triggered = whispertrad._maybe_open_onboarding(
                cfg={"general": {"onboarding_completed": False}},
                launcher=launcher)
            self.assertTrue(triggered)
            self.assertTrue(started.wait(2))
            self.assertIsNot(threads[0], threading.current_thread())
            self.assertTrue(threads[0].daemon)
            self.assertEqual(threads[0].name, "onboarding-open")
        finally:
            release.set()
        for t in threads:
            t.join(2)
        self.assertFalse(whispertrad._maybe_open_onboarding(
            cfg={"general": {"onboarding_completed": True}},
            launcher=launcher))


class OpenOnboardingGuiTest(unittest.TestCase):
    """Ticket 03: open_onboarding_gui shares the settings-window guard and
    queues the onboarding request with a background warmup callback."""

    def setUp(self):
        self._saved_win = whispertrad._settings_win
        self._saved_reqs = whispertrad._settings_gui_reqs
        self._saved_log_win = whispertrad._log_win
        whispertrad._settings_win = None
        whispertrad._settings_gui_reqs = queue.Queue()
        self.addCleanup(self._restore)

    def _restore(self):
        whispertrad._settings_win = self._saved_win
        whispertrad._settings_gui_reqs = self._saved_reqs
        whispertrad._log_win = self._saved_log_win

    def test_onboarding_request_tuple_and_background_warmup_callback(self):
        cfg_path = os.path.join("C:/fake", "settings.json")
        with mock.patch.object(whispertrad, "_ensure_settings_gui") as ensure, \
                mock.patch.object(whispertrad.paths, "settings_file",
                                  return_value=cfg_path):
            whispertrad.open_onboarding_gui()
        ensure.assert_called_once_with()
        tag, arg, on_close = whispertrad._settings_gui_reqs.get_nowait()
        self.assertEqual(tag, "onboarding")
        self.assertIsInstance(arg, tuple)
        self.assertEqual(len(arg), 2)
        self.assertEqual(arg[0], cfg_path)
        self.assertIs(arg[1], whispertrad._trigger_warmup_async)
        self.assertIs(on_close, whispertrad._settings_closed)
        self.assertIsNotNone(whispertrad._settings_win)

        started = threading.Event()
        release = threading.Event()
        seen = []

        def fake_warmup():
            cur = threading.current_thread()
            seen.append((cur.name, cur.daemon))
            started.set()
            release.wait(5)

        try:
            with mock.patch.object(whispertrad, "_warmup_models", fake_warmup):
                t0 = time.perf_counter()
                arg[1]()
                elapsed = time.perf_counter() - t0
                self.assertLess(elapsed, 0.2,
                                "warmup callback must not run inline")
                self.assertTrue(started.wait(2))
            self.assertEqual(seen, [("model-warmup", True)])
        finally:
            release.set()
        for t in threading.enumerate():
            if t.name == "model-warmup":
                t.join(2)

    def test_open_onboarding_and_settings_are_mutually_exclusive(self):
        with mock.patch.object(whispertrad, "_ensure_settings_gui") as ensure, \
                mock.patch.object(whispertrad.paths, "settings_file",
                                  return_value="cfg.json"), \
                mock.patch.object(whispertrad.paths, "log_path",
                                  return_value="app.log"):
            whispertrad.open_onboarding_gui()
            self.assertEqual(whispertrad._settings_gui_reqs.qsize(), 1)
            self.assertIsNotNone(whispertrad._settings_win)

            # no settings window on top of an open onboarding wizard
            whispertrad.open_settings_gui()
            self.assertEqual(whispertrad._settings_gui_reqs.qsize(), 1)
            self.assertEqual(ensure.call_count, 1)

            # closing the wizard clears the shared guard
            whispertrad._settings_closed()
            self.assertIsNone(whispertrad._settings_win)

            # settings now opens; onboarding cannot double-open over it
            whispertrad.open_settings_gui()
            self.assertEqual(whispertrad._settings_gui_reqs.qsize(), 2)
            self.assertEqual(whispertrad._settings_gui_reqs.get_nowait()[0],
                             "onboarding")
            tag, arg, on_close = whispertrad._settings_gui_reqs.get_nowait()
            self.assertEqual(tag, "settings")
            self.assertEqual(arg, "cfg.json")
            self.assertIs(on_close, whispertrad._settings_closed)

            whispertrad.open_onboarding_gui()
            self.assertEqual(ensure.call_count, 2)
            self.assertEqual(whispertrad._settings_gui_reqs.qsize(), 0)

    def test_open_onboarding_failure_clears_guard_and_logs(self):
        logged = []
        with mock.patch.object(
                whispertrad, "_ensure_settings_gui",
                side_effect=RuntimeError("qt boot failed")), \
                mock.patch.object(whispertrad, "log", logged.append):
            whispertrad.open_onboarding_gui()
        self.assertIsNone(whispertrad._settings_win)
        self.assertTrue(any(
            "open onboarding gui failed: RuntimeError('qt boot failed')"
            in line for line in logged))

        logged[:] = []
        with mock.patch.object(whispertrad, "_ensure_settings_gui"), \
                mock.patch.object(whispertrad._settings_gui_reqs, "put",
                                  side_effect=RuntimeError("queue broken")), \
                mock.patch.object(whispertrad, "log", logged.append):
            whispertrad.open_onboarding_gui()
        self.assertIsNone(whispertrad._settings_win)
        self.assertTrue(any(
            "open onboarding gui failed: RuntimeError('queue broken')"
            in line for line in logged))


class TrayMenuItemsTest(unittest.TestCase):
    """Ticket 03: the tray keeps exactly its original five entries."""

    def test_tray_menu_has_exactly_the_five_original_items(self):
        items = []

        class FakeIcon:
            def __init__(self, *args, **kwargs):
                pass

            def run(self):
                pass

        def fake_menu_item(text, action, **kwargs):
            label = text(None) if callable(text) else text
            items.append(label)
            return types.SimpleNamespace(label=label, action=action)

        fake_pystray = types.SimpleNamespace(
            Menu=lambda *a, **k: types.SimpleNamespace(items=a),
            MenuItem=fake_menu_item,
            Icon=FakeIcon)
        fake_pil = types.SimpleNamespace(Image=object(), ImageDraw=object())
        fake_app_icon = types.SimpleNamespace(
            is_light_taskbar=lambda: False,
            render_tray_icon=lambda state, size, light_taskbar: object())
        saved = (whispertrad._tray_icons, whispertrad._tray_icon,
                 whispertrad._tray_state)
        self.addCleanup(setattr, whispertrad, "_tray_icons", saved[0])
        self.addCleanup(setattr, whispertrad, "_tray_icon", saved[1])
        self.addCleanup(setattr, whispertrad, "_tray_state", saved[2])
        with mock.patch.dict(sys.modules, {
                "pystray": fake_pystray,
                "PIL": fake_pil,
                "app_icon": fake_app_icon}), \
                mock.patch.object(whispertrad, "_patch_pystray_message_filter",
                                  lambda: True), \
                mock.patch.object(whispertrad, "current_settings",
                                  lambda: {}), \
                mock.patch.object(whispertrad, "_controller", None), \
                mock.patch.object(whispertrad.model_resolution,
                                  "backend_label", lambda cfg: "Fake"):
            whispertrad._start_tray()
        self.assertEqual(len(items), 5)
        self.assertEqual(set(items), {
            "設定", "暫停錄音", "開啟 Debug Log", "咪高峰診斷", "退出"})
        self.assertNotIn("新手導覽", items)


class AsyncUiDispatchTest(unittest.TestCase):
    """Hook-thread bubble/notify calls must never block WH_KEYBOARD_LL."""

    def tearDown(self):
        whispertrad._ui_queue.join()

    def test_notify_async_returns_before_slow_notify_completes(self):
        from unittest import mock

        started = threading.Event()
        release = threading.Event()
        calls = []

        def slow_notify(msg, accent=False, hold_s=2.5):
            calls.append((msg, accent, hold_s))
            started.set()
            release.wait(5)

        try:
            with mock.patch.object(whispertrad, "notify", slow_notify):
                t0 = time.perf_counter()
                whispertrad.notify_async("Still processing, please wait...")
                elapsed = time.perf_counter() - t0
                self.assertLess(elapsed, 0.1)
                self.assertTrue(started.wait(2))
                release.set()
                whispertrad._ui_queue.join()
        finally:
            release.set()
        self.assertEqual(calls, [("Still processing, please wait...", False, 2.5)])

    def test_bubble_mode_and_hide_async_preserve_fifo_order(self):
        from unittest import mock

        events = []

        def slow_mode(mode, text="", hold_s=0):
            if mode == "locked":
                time.sleep(0.05)
            events.append(("mode", mode, text, hold_s))

        def record_hide():
            events.append(("hide",))

        with mock.patch.object(whispertrad, "bubble_mode", slow_mode), \
                mock.patch.object(whispertrad, "bubble_hide", record_hide):
            whispertrad.bubble_mode_async("locked")
            whispertrad.bubble_mode_async("processing")
            whispertrad.bubble_hide_async()
            whispertrad._ui_queue.join()

        self.assertEqual(events, [
            ("mode", "locked", "", 0),
            ("mode", "processing", "", 0),
            ("hide",),
        ])

    def test_ui_worker_survives_callback_exception(self):
        from unittest import mock

        events = []
        logged = []

        def boom():
            raise RuntimeError("paint failed")

        with mock.patch.object(whispertrad, "log", logged.append):
            whispertrad._post_ui(boom)
            whispertrad._post_ui(events.append, "after")
            whispertrad._ui_queue.join()

        self.assertEqual(events, ["after"])
        self.assertTrue(any("ui dispatch error" in line for line in logged))

    def test_main_wires_non_blocking_ui_callbacks(self):
        captured = {}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        orig_init_session = whispertrad.Session
        orig_init_ctrl = whispertrad._controller_mod.DictationController

        def capture_session(*args, **kwargs):
            captured["session"] = kwargs
            return orig_init_session(*args, **kwargs)

        def capture_ctrl(*args, **kwargs):
            captured["controller"] = kwargs
            return orig_init_ctrl(*args, **kwargs)

        from unittest import mock
        boot_main_in_sandbox(self, tmp, extra_patches=[
            mock.patch.object(whispertrad, "Session", capture_session),
            mock.patch.object(whispertrad._controller_mod,
                              "DictationController", capture_ctrl),
        ])
        self.assertIs(captured["session"]["bubble"],
                      whispertrad.bubble_mode_async)
        self.assertIs(captured["session"]["hide_bubble"],
                      whispertrad.bubble_hide_async)
        self.assertIs(captured["session"]["preview"],
                      whispertrad.bubble_preview_async)
        self.assertIs(captured["controller"]["bubble"],
                      whispertrad.bubble_mode_async)
        self.assertIs(captured["controller"]["notify"],
                      whispertrad.notify_async)


if __name__ == "__main__":
    unittest.main()
