# Tests for the settings GUI's testable seams (no GUI rendering, no real mic).
#
# _MicTest drives a fake input stream + fake playback so the capture/metre/play
# choreography is unit-testable without a sound card. backend_label lives in
# settings and is covered in test_settings; here we only exercise the mic-test
# control flow.
import io
import json
import os
import queue
import shutil
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6 import QtCore, QtWidgets  # noqa: E402

# One QApplication for the whole module, created before settings_gui pulls in
# qfluentwidgets. qfluentwidgets' module-level qconfig becomes a dangling
# C++ object once its originating QApplication is deleted, so the app must
# outlive every test.
_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

import autostart  # noqa: E402
import settings_gui  # noqa: E402
from settings_gui import _MicTest, _MicSignals  # noqa: E402


_app = None


def _pump():
    """Run pending Qt timer callbacks (QTimer.singleShot posts to the loop)."""
    global _app
    app = QtCore.QCoreApplication.instance()
    if app is None:
        app = QtCore.QCoreApplication([])
        _app = app
    app.processEvents()


_gpu_probe_patch = None


def setUpModule():
    """Never touch the real GPU / nvidia-smi during GUI tests."""
    global _gpu_probe_patch
    _gpu_probe_patch = mock.patch.object(
        settings_gui.gpu_info, "probe",
        side_effect=lambda: settings_gui.gpu_info.empty_snapshot(
            error="stubbed in tests", cuda_reason="stubbed in tests"))
    _gpu_probe_patch.start()


def tearDownModule():
    global _gpu_probe_patch
    if _gpu_probe_patch is not None:
        _gpu_probe_patch.stop()
        _gpu_probe_patch = None


def _flush_deleted_windows():
    """Execute queued deleteLater() calls so qfluentwidgets' styleSheetManager
    drops finished test windows instead of re-styling every leaked widget."""
    app = QtCore.QCoreApplication.instance()
    if app is not None:
        QtCore.QCoreApplication.sendPostedEvents(
            None, QtCore.QEvent.DeferredDelete)
        app.processEvents()


def _teardown_app():
    """Drain events only. The module-level QApplication is never deleted."""
    global _app
    _flush_deleted_windows()
    _app = None


class FakeStream:
    def __init__(self, data):
        self._data = data
        self._pos = 0
        self.started = False
        self.stopped = False
        self.closed = False

    def start(self):
        self.started = True

    def read(self, window):
        chunk = self._data[self._pos:self._pos + window]
        self._pos += len(chunk)
        return chunk.copy(), None

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


class MicTestChoreographyTest(unittest.TestCase):
    def tearDown(self):
        _teardown_app()

    def test_records_plays_and_reads_rms(self):
        import numpy as np
        data = np.full(48000, 0.1, dtype=np.float32)  # 3s @ 16k
        played = []
        meter_values = []

        class Meter:
            def setValue(self, v):
                meter_values.append(v)

        def open_stream(device, samplerate):
            self.assertEqual(device, None)  # "default" -> None
            return FakeStream(data)

        def play(audio, samplerate):
            played.append((audio, samplerate))

        mt = _MicTest("default", meter=Meter(), open_stream=open_stream,
                      play=play, sleep=lambda s: None)
        mt._run()
        _pump()
        self.assertTrue(played)
        audio, rate = played[0]
        self.assertEqual(rate, 16000)
        self.assertAlmostEqual(float(np.mean(audio)), 0.1, places=3)
        self.assertTrue(meter_values)

    def test_empty_capture_does_not_crash(self):
        import numpy as np
        mt = _MicTest("default", meter=None,
                      open_stream=lambda d, s: FakeStream(np.zeros(0)),
                      play=lambda a, s: self.fail("should not play"),
                      sleep=lambda s: None)
        mt._run()  # must not raise

    def test_stream_error_bails_out(self):
        def bad_open(device, samplerate):
            raise RuntimeError("no device")

        mt = _MicTest("default", meter=None, open_stream=bad_open,
                      play=lambda a, s: self.fail("should not play"),
                      sleep=lambda s: None)
        mt._run()  # must not raise

    def test_signals_cross_thread_deliver_to_main_loop(self):
        """Regression: worker-thread _run must reach the GUI thread.

        The mic test runs on a plain threading.Thread with no Qt event loop;
        a QTimer.singleShot scheduled from there is silently lost. Signals
        emitted on a QObject use a queued connection, so they land in the
        main loop and the meter/state/error UI actually updates.
        """
        import threading
        import numpy as np
        data = np.full(48000, 0.1, dtype=np.float32)
        meter_values = []
        states = []
        errors = []

        class Meter:
            def setValue(self, v):
                meter_values.append(v)

        sig = _MicSignals()
        sig.meter.connect(meter_values.append)
        sig.state.connect(states.append)
        sig.error.connect(errors.append)

        mt = _MicTest("default", meter=None, signals=sig,
                      open_stream=lambda d, s: FakeStream(data),
                      play=lambda a, s: None,
                      sleep=lambda s: None)
        mt.DURATION = 0.1
        t = threading.Thread(target=mt._run, daemon=True)
        t.start()
        t.join(5)
        # pump pending queued-signal deliveries
        for _ in range(5):
            _pump()
        self.assertIn("playing", states)
        self.assertTrue(meter_values)
        self.assertEqual(errors, [])


    def test_native_rate_fallback_goes_through_the_seam(self):
        """The WASAPI native-rate ladder is audio_io's; the adapter only reads.

        No open_stream is injected, so this exercises the full real path:
        resolve -> 16k open rejected -> native-rate reopen -> resample -> play.
        """
        import sys
        from unittest import mock
        import numpy as np
        if "sounddevice" in sys.modules:
            del sys.modules["sounddevice"]
        fake_sd = mock.Mock()
        fake_sd.query_devices.return_value = [
            {"name": "Mic", "hostapi": 0, "max_input_channels": 1,
             "default_samplerate": 48000}]
        fake_sd.query_hostapis.return_value = []
        stream = FakeStream(np.full(48000, 0.2, dtype=np.float32))

        def _input(**kwargs):
            if kwargs.get("samplerate") == 16000:
                raise RuntimeError("16k rejected")
            return stream

        fake_sd.InputStream.side_effect = _input
        played = []
        with mock.patch.dict(sys.modules):
            sys.modules["sounddevice"] = fake_sd
            mt = _MicTest("Mic", meter=None,
                          play=lambda a, s: played.append((a, s)),
                          sleep=lambda s: None)
            mt._run()
            _pump()
        self.assertTrue(played)
        audio, rate = played[0]
        self.assertEqual(rate, 16000)
        self.assertAlmostEqual(float(np.mean(audio)), 0.2, places=3)

    def test_mic_test_has_no_fallback_ladder_of_its_own(self):
        """The duplicated open/except/query-device/resample ladder is gone."""
        self.assertFalse(hasattr(_MicTest, "_default_open_stream"))


class FakeBackend:
    """Copies a tiny fixture into `dest`; no network."""

    def planned_size(self, spec):
        return spec.get("size_bytes") or 1

    def install(self, spec, dest, progress, cancel=None):
        os.makedirs(dest, exist_ok=True)
        with open(os.path.join(dest, "model.bin"), "wb") as f:
            f.write(b"x" * 128)
        if progress:
            progress(1, 2, "downloading")
            progress(2, 2, "storing")


class RasingBackend:
    def planned_size(self, spec):
        return 1

    def install(self, spec, dest, progress, cancel=None):
        raise RuntimeError("network down")


class CancelBackend:
    def planned_size(self, spec):
        return 1

    def install(self, spec, dest, progress, cancel=None):
        progress(1, 100, "downloading")
        if cancel is not None:
            cancel.set()
        raise RuntimeError("已取消下載")


class ModelInstallWorkerTest(unittest.TestCase):
    SPEC = {
        "id": "whisper-small",
        "engine": "whisper",
        "repo": "Systran/faster-whisper-small",
        "convert": False,
        "languages": ["多語言"],
        "size_bytes": 1000,
        "label": "Whisper Small",
    }

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg_path = os.path.join(self.tmp, "settings.json")

    def tearDown(self):
        _teardown_app()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _base_cfg(self):
        from settings import get_settings
        return get_settings(self.cfg_path)

    def _rig(self, backend, cancel=None):
        from settings_gui import _ModelInstallSignals
        sig = _ModelInstallSignals()
        got = {"done": [], "err": [], "cancel": [], "prog": []}
        sig.done.connect(got["done"].append)
        sig.error.connect(got["err"].append)
        sig.cancelled.connect(lambda: got["cancel"].append(True))
        sig.progress.connect(lambda *a: got["prog"].append(a))
        from settings_gui import _ModelInstall
        worker = _ModelInstall(self._base_cfg(), self.SPEC, backend,
                               signals=sig, base_dir=self.tmp, cancel=cancel)
        return worker, got

    def test_downloads_registers_and_reports_progress(self):
        import model_manager as mm
        import settings as settings_mod
        worker, got = self._rig(FakeBackend())
        worker._run()
        _pump()
        self.assertEqual(got["err"], [])
        self.assertEqual(len(got["done"]), 1)
        self.assertTrue(got["prog"])
        cfg = got["done"][0]
        entry = settings_mod.installed_entry(cfg, "whisper-small")
        self.assertIsNotNone(entry)
        self.assertTrue(entry["source_dir"].startswith(self.tmp))
        self.assertTrue(os.path.isfile(
            os.path.join(entry["source_dir"], "model.bin")))

    def test_backend_error_is_reported(self):
        worker, got = self._rig(RasingBackend())
        worker._run()
        _pump()
        self.assertEqual(got["done"], [])
        self.assertEqual(len(got["err"]), 1)
        self.assertIn("network down", got["err"][0])

    def test_cancel_during_download_is_not_an_error(self):
        worker, got = self._rig(CancelBackend())
        worker._run()
        _pump()
        self.assertEqual(got["err"], [])
        self.assertEqual(got["cancel"], [True])
        self.assertEqual(got["done"], [])

    def test_precancelled_worker_reports_cancelled(self):
        import threading
        ev = threading.Event()
        ev.set()
        worker, got = self._rig(RasingBackend(), cancel=ev)
        worker._run()
        _pump()
        self.assertEqual(got["err"], [])
        self.assertEqual(got["cancel"], [True])

    def test_reinstall_same_id_overwrites_registry(self):
        import model_manager as mm
        import settings as settings_mod
        cfg = self._base_cfg()
        for _ in range(2):
            w, g = self._rig(FakeBackend())
            w._run()
            _pump()
            cfg = g["done"][0]
        ids = [e["id"] for e in settings_mod.installed_models(cfg)]
        self.assertEqual(ids.count("whisper-small"), 1)

    def test_engine_deps_run_before_model_install_and_emit_progress(self):
        order = []

        def fake_ensure(spec, **kwargs):
            order.append("deps")
            on_stage = kwargs.get("on_stage")
            if on_stage is not None:
                on_stage(1, 2, "安裝引擎組件…")
            return ["whisper-cuda"]

        def fake_install(cfg, spec, backend, **kwargs):
            order.append("model")
            return cfg

        worker, got = self._rig(FakeBackend())
        with mock.patch.object(
                settings_gui.runtime_deps, "ensure_engine_deps",
                side_effect=fake_ensure) as ensure, \
                mock.patch.object(
                    settings_gui.mm, "install",
                    side_effect=fake_install) as install:
            worker._run()
        _pump()
        self.assertEqual(order, ["deps", "model"])
        ensure.assert_called_once()
        self.assertEqual(ensure.call_args.args[0], self.SPEC)
        self.assertIs(ensure.call_args.kwargs["cancel_event"], worker.cancel)
        install.assert_called_once()
        self.assertIn((0, 0, "installing_deps"), got["prog"])
        self.assertEqual(got["err"], [])
        self.assertEqual(len(got["done"]), 1)

    def test_engine_deps_cancel_emits_cancelled_and_skips_model_install(self):
        def fake_ensure(spec, **kwargs):
            raise RuntimeError("已取消安裝")

        worker, got = self._rig(FakeBackend())
        with mock.patch.object(
                settings_gui.runtime_deps, "ensure_engine_deps",
                side_effect=fake_ensure), \
                mock.patch.object(settings_gui.mm, "install") as install:
            worker._run()
        _pump()
        install.assert_not_called()
        self.assertEqual(got["cancel"], [True])
        self.assertEqual(got["err"], [])
        self.assertEqual(got["done"], [])

    def test_progress_signal_preserves_64bit_byte_counts(self):
        """Regression: >2 GiB totals must not truncate through Signal(int)."""
        import threading
        from settings_gui import _ModelInstallSignals
        sig = _ModelInstallSignals()
        got = []
        sig.progress.connect(lambda *a: got.append(a))
        total = 12_348_825_092

        def worker():
            sig.progress.emit(7594, total, "downloading")
            sig.progress.emit(total // 2, total, "downloading")

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(5)
        for _ in range(10):
            _pump()
        self.assertEqual(
            got,
            [(7594, total, "downloading"),
             (total // 2, total, "downloading")])

    def test_engine_deps_failure_reports_error_and_skips_model_install(self):
        def fake_ensure(spec, **kwargs):
            raise RuntimeError("network error")

        worker, got = self._rig(FakeBackend())
        with mock.patch.object(
                settings_gui.runtime_deps, "ensure_engine_deps",
                side_effect=fake_ensure), \
                mock.patch.object(settings_gui.mm, "install") as install:
            worker._run()
        _pump()
        install.assert_not_called()
        self.assertEqual(len(got["err"]), 1)
        self.assertIn("安裝引擎組件失敗", got["err"][0])
        self.assertIn("network error", got["err"][0])
        self.assertEqual(got["cancel"], [])
        self.assertEqual(got["done"], [])

    def test_engine_deps_failure_prints_traceback_to_stderr(self):
        stderr = io.StringIO()

        def fake_ensure(spec, **kwargs):
            raise RuntimeError("deps exploded")

        worker, got = self._rig(FakeBackend())
        with mock.patch.object(
                settings_gui.runtime_deps, "ensure_engine_deps",
                side_effect=fake_ensure), \
                mock.patch.object(sys, "stderr", stderr):
            worker._run()
        _pump()
        text = stderr.getvalue()
        self.assertIn("Traceback (most recent call last)", text)
        self.assertIn("RuntimeError: deps exploded", text)
        self.assertEqual(len(got["err"]), 1)
        self.assertIn("deps exploded", got["err"][0])

    def test_model_install_failure_prints_traceback_to_stderr(self):
        stderr = io.StringIO()

        def fake_install(cfg, spec, backend, **kwargs):
            raise RuntimeError("model exploded")

        worker, got = self._rig(FakeBackend())
        with mock.patch.object(
                settings_gui.runtime_deps, "ensure_engine_deps",
                return_value=[]), \
                mock.patch.object(
                    settings_gui.mm, "install", side_effect=fake_install), \
                mock.patch.object(sys, "stderr", stderr):
            worker._run()
        _pump()
        text = stderr.getvalue()
        self.assertIn("Traceback (most recent call last)", text)
        self.assertIn("RuntimeError: model exploded", text)
        self.assertEqual(len(got["err"]), 1)
        self.assertIn("model exploded", got["err"][0])

    def test_non_slim_engine_deps_noop_still_installs_model(self):
        import settings as settings_mod
        worker, got = self._rig(FakeBackend())
        with mock.patch.object(
                settings_gui.runtime_deps, "ensure_engine_deps",
                return_value=[]) as ensure:
            worker._run()
        _pump()
        ensure.assert_called_once()
        self.assertEqual(got["err"], [])
        self.assertEqual(len(got["done"]), 1)
        self.assertIsNotNone(
            settings_mod.installed_entry(got["done"][0], "whisper-small"))


class ModelManagerPageSmokeTest(unittest.TestCase):
    """Instantiate the real settings window offscreen; no network."""

    def tearDown(self):
        _teardown_app()

    def test_window_builds_and_search_filters(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        tmp = tempfile.mkdtemp()
        try:
            from settings_gui import SettingsWindow
            win = SettingsWindow(os.path.join(tmp, "settings.json"))
            self.addCleanup(_flush_deleted_windows)
            self.addCleanup(win.deleteLater)
            self.assertTrue(win.models_page.rows)
            win.models_page.search.setText("cantonese")
            _pump()
            self.assertIn("whisper-large-v2-cantonese",
                          list(win.models_page.rows))
            win.models_page.search.setText("turbo")
            _pump()
            self.assertIn("whisper-large-v3-turbo",
                          list(win.models_page.rows))
            win.models_page.search.setText("")
            _pump()
            self.assertTrue(win.models_page.rows)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_catalog_install_updates_rows_and_registry(self):
        import paths
        import model_manager as mm
        import settings as settings_mod
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        tmp = tempfile.mkdtemp()
        original = paths.user_models_dir
        paths.user_models_dir = lambda: tmp
        try:
            from settings_gui import SettingsWindow
            win = SettingsWindow(os.path.join(tmp, "settings.json"))
            self.addCleanup(_flush_deleted_windows)
            self.addCleanup(win.deleteLater)
            page = win.models_page
            page._backend = FakeBackend()
            page.search.setText("whisper-tiny")
            _pump()
            entry = page._entries.get("whisper-tiny")
            self.assertIsNotNone(entry)
            page._install_entry(entry)
            for _ in range(100):
                _pump()
                import time
                time.sleep(0.02)
                if "whisper-tiny" not in page.installing:
                    break
            self.assertNotIn("whisper-tiny", page.installing)
            self.assertIsNotNone(settings_mod.installed_entry(win.cfg, "whisper-tiny"))
            status = page.rows["whisper-tiny"]["status"].text()
            self.assertEqual(status, "已安裝")
        finally:
            paths.user_models_dir = original
            shutil.rmtree(tmp, ignore_errors=True)


class ModelTabTest(unittest.TestCase):
    """Ticket 04: the 模型 tab's 目前模型 / 模型選擇 / 模型庫 tiles."""

    BANNED_HEX = ("#16a34a", "#7a7a7a", "#0078d4")

    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(_flush_deleted_windows)

    def _win(self):
        from settings_gui import SettingsWindow
        return SettingsWindow(os.path.join(self.tmp, "settings.json"))

    def _saved_cfg(self):
        with open(os.path.join(self.tmp, "settings.json"), encoding="utf-8") as f:
            return json.load(f)

    def _save_quietly(self, win):
        with mock.patch.object(settings_gui.autostart, "apply_intent"), \
                mock.patch.object(settings_gui.InfoBar, "success"):
            return win.save()

    def test_model_tab_has_three_tiles_and_an_honest_summary(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.select_tab("model")
        page = win.model_page
        self.assertEqual(page.header.title_label.text(), "模型")
        self.assertTrue(page.header.description_label.text())
        self.assertEqual(page.summary_tile.caption_text(), "目前模型")
        self.assertEqual(page.selection_tile.caption_text(), "模型選擇")
        self.assertEqual(win.models_page.caption_text(), "模型庫")
        self.assertEqual(page.summary_tile.value_text(), "SenseVoiceSmall")
        self.assertEqual(page.status_label.text(), "CUDA · auto · 本機")
        # the summary is derived from the real selected values, not a fixed label
        page.compute.setCurrentText("cpu")
        self.assertEqual(page.status_label.text(), "CPU · int8 · 本機")
        self.assertNotIn("CUDA", page.status_label.text())
        idx = page.model.findData("whisper-large-v2-cantonese")
        page.model.setCurrentIndex(idx)
        self.assertEqual(page.summary_tile.value_text(),
                         "Whisper large-v2 (Cantonese)")
        win.revert_button.click()
        self.assertEqual(page.status_label.text(), "CUDA · auto · 本機")
        self.assertEqual(page.summary_tile.value_text(), "SenseVoiceSmall")

    def test_model_choice_combos_keep_raw_values_and_round_trip(self):
        import model_resolution as mr
        win = self._win()
        self.addCleanup(win.deleteLater)
        page = win.model_page
        opts = mr.preset_options_for(win.cfg)
        self.assertEqual(page.model.count(), len(opts))
        self.assertEqual(
            [page.model.itemData(i) for i in range(page.model.count())],
            list(opts))
        self.assertEqual(
            [page.model.itemText(i) for i in range(page.model.count())],
            [mr.preset_label(p, win.cfg) for p in opts])
        self.assertEqual(
            [page.compute.itemData(i) for i in range(page.compute.count())],
            ["cuda", "cpu"])
        texts = [page.compute.itemText(i) for i in range(page.compute.count())]
        self.assertEqual(texts, ["顯示卡（CUDA）", "處理器（CPU）"])
        self.assertEqual(page.compute.currentText(), "cuda")
        self.assertEqual(page.compute.currentData(), "cuda")

        page.compute.setCurrentText("cpu")
        self.assertEqual(page.compute.currentText(), "cpu")
        self.assertEqual(page.compute.currentData(), "cpu")
        idx = page.model.findData("whisper-large-v2-cantonese")
        page.model.setCurrentIndex(idx)
        self.assertTrue(win.save_button.isEnabled())
        self._save_quietly(win)
        cfg = self._saved_cfg()
        self.assertEqual(cfg["model"]["device"], "cpu")
        self.assertEqual(cfg["model"]["preset"], "whisper-large-v2-cantonese")

        reopened = self._win()
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.model_page.compute.currentText(), "cpu")
        self.assertEqual(reopened.model_page.model.currentData(),
                         "whisper-large-v2-cantonese")
        self.assertEqual(reopened.model_page.status_label.text(),
                         "CPU · int8 · 本機")
        self.assertEqual(reopened.model_page.summary_tile.value_text(),
                         "Whisper large-v2 (Cantonese)")
        self.assertFalse(reopened.save_button.isEnabled())

    def test_model_library_search_line_edit_filters_live_and_restores(self):
        import model_manager as mm
        win = self._win()
        self.addCleanup(win.deleteLater)
        page = win.models_page
        self.assertIsInstance(page.search, settings_gui.SearchLineEdit)
        self.assertTrue(page.search.placeholderText())
        all_ids = [e["id"] for e in mm.search("")]
        self.assertEqual(list(page.rows), all_ids)
        page.search.setText("cantonese")
        _pump()
        self.assertEqual(list(page.rows),
                         [e["id"] for e in mm.search("cantonese")])
        self.assertIn("whisper-large-v2-cantonese", page.rows)
        page.search.setText("turbo")
        _pump()
        self.assertIn("whisper-large-v3-turbo", page.rows)
        page.search.setText("zzz-no-such-model")
        _pump()
        self.assertEqual(page.rows, {})
        page.search.setText("")
        _pump()
        self.assertEqual(list(page.rows), all_ids)

    def test_model_library_rows_are_compact_and_scroll_in_their_own_area(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.show()
        win.select_tab("model")
        _pump()
        page = win.models_page
        self.assertIsInstance(page.list_scroll, QtWidgets.QScrollArea)
        self.assertTrue(page.list_scroll.widgetResizable())
        self.assertIs(page.list_scroll.widget(), page.list_card)
        self.assertGreater(page.list_scroll.verticalScrollBar().maximum(), 0)
        self.assertGreater(page.list_card.height(),
                           page.list_scroll.viewport().height())
        self.assertLessEqual(page.list_scroll.maximumHeight(), 400)
        self.assertTrue(page.rows)
        for row in page.rows.values():
            self.assertGreaterEqual(row["container"].height(), 48)
            self.assertLessEqual(row["container"].height(), 90)
            self.assertTrue(row["title"].text())
            self.assertTrue(row["description"].text())
            self.assertTrue(row["size"].text())
            self.assertEqual(row["status"].text(), "未安裝")
            self.assertEqual(row["status"].property("state"), "missing")
            self.assertEqual(row["status"].styleSheet(), "")
            self.assertFalse(row["install_btn"].isHidden())
            self.assertTrue(row["delete_btn"].isHidden())
        # 1px separators + token-driven status states, no legacy hex anywhere
        self.assertIn("QFrame#ModelRow", win.styleSheet())
        self.assertIn("border-bottom: 1px solid", win.styleSheet())
        self.assertIn('QLabel#ModelStatus[state="installed"]', win.styleSheet())
        for bad in self.BANNED_HEX:
            self.assertNotIn(bad, win.styleSheet())
            for row in page.rows.values():
                self.assertNotIn(bad, row["status"].styleSheet())

    def test_model_tab_token_qss_uses_only_the_palette(self):
        import re
        from settings_gui import _palette, _tile_stylesheet
        from settings_gui import _model_control_qss, _model_button_qss
        for dark in (True, False):
            tokens = _palette(dark, "#22D2FF")
            pool = {v.upper() for v in tokens.values()
                    if isinstance(v, str) and v.startswith("#")}
            for qss in (_tile_stylesheet(tokens), _model_control_qss(tokens),
                        _model_button_qss(tokens)):
                hexes = set(re.findall(r"#[0-9A-Fa-f]{6}", qss))
                self.assertTrue(hexes <= pool, hexes - pool)

    def test_model_list_transparent_background_matches_the_plain_qwidget(self):
        # Regression: the list card is a plain QWidget, so a QFrame#ModelList
        # selector never matched it. In light theme its QFrame host showed
        # through as a black box behind the rows after a live theme switch.
        from PySide6 import QtWidgets
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.select_tab("model")
        page = win.models_page
        self.assertIs(type(page.list_card), QtWidgets.QWidget)
        self.assertEqual(page.list_card.objectName(), "ModelList")
        self.assertIn("QWidget#ModelList {", win.styleSheet())
        self.assertNotIn("QFrame#ModelList ", win.styleSheet())
        # the token rule keeps the card transparent in both themes
        from settings_gui import _palette, _tile_stylesheet
        for dark in (True, False):
            qss = _tile_stylesheet(_palette(dark, "#22D2FF"))
            self.assertIn("QWidget#ModelList { background: transparent;", qss)
        # and a live switch to light must not turn the card opaque
        win.appearance_page.theme.setCurrentText("light")
        _pump()
        self.assertFalse(page.list_card.autoFillBackground())
        self.assertFalse(page.list_scroll.viewport().autoFillBackground())

    def test_install_sets_the_installed_chip_when_done(self):
        import paths
        import settings as settings_mod
        original = paths.user_models_dir
        paths.user_models_dir = lambda: self.tmp
        try:
            win = self._win()
            self.addCleanup(win.deleteLater)
            page = win.models_page
            page._backend = FakeBackend()
            page.search.setText("whisper-tiny")
            _pump()
            entry = page._entries["whisper-tiny"]
            page._install_entry(entry)
            self.assertEqual(page.rows["whisper-tiny"]["install_btn"].text(),
                             "取消")
            self.assertEqual(page.rows["whisper-tiny"]["status"].property("state"),
                             "busy")
            self.assertFalse(page.rows["whisper-tiny"]["bar"].isHidden())
            for _ in range(100):
                _pump()
                import time
                time.sleep(0.02)
                if "whisper-tiny" not in page.installing:
                    break
            self.assertNotIn("whisper-tiny", page.installing)
            self.assertIsNotNone(
                settings_mod.installed_entry(win.cfg, "whisper-tiny"))
            row = page.rows["whisper-tiny"]
            self.assertEqual(row["status"].text(), "已安裝")
            self.assertEqual(row["status"].property("state"), "installed")
            self.assertEqual(row["status"].styleSheet(), "")
            self.assertTrue(row["install_btn"].isHidden())
            self.assertFalse(row["delete_btn"].isHidden())
        finally:
            paths.user_models_dir = original

    def test_install_progress_text_and_cancel_state_use_the_busy_token(self):
        import threading
        import paths
        original = paths.user_models_dir
        paths.user_models_dir = lambda: self.tmp

        class GatedBackend(FakeBackend):
            def __init__(self):
                self.started = threading.Event()
                self.release = threading.Event()

            def install(self, spec, dest, progress, cancel=None):
                os.makedirs(dest, exist_ok=True)
                if progress:
                    progress(1, 2, "downloading")
                self.started.set()
                self.release.wait(5)

        try:
            win = self._win()
            self.addCleanup(win.deleteLater)
            page = win.models_page
            page._backend = GatedBackend()
            page.search.setText("whisper-tiny")
            _pump()
            page._install_entry(page._entries["whisper-tiny"])
            for _ in range(100):
                _pump()
                if page._backend.started.is_set():
                    break
                import time
                time.sleep(0.01)
            row = page.rows["whisper-tiny"]
            self.assertEqual(row["status"].text(), "下載緊 50%…")
            self.assertEqual(row["status"].property("state"), "busy")
            self.assertEqual(row["install_btn"].text(), "取消")
            self.assertEqual(row["install_btn"].objectName(), "ModelCancelButton")
            page._backend.release.set()
            for _ in range(100):
                _pump()
                if "whisper-tiny" not in page.installing:
                    break
                import time
                time.sleep(0.02)
            self.assertNotIn("whisper-tiny", page.installing)
            self.assertEqual(page.rows["whisper-tiny"]["status"].text(), "已安裝")
        finally:
            paths.user_models_dir = original

    def test_installing_deps_progress_is_indeterminate(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        page = win.models_page
        self.assertEqual(
            page._PROGRESS_LABEL["installing_deps"], "安裝引擎組件…")
        self.assertEqual(
            page._STATUS_LABEL["installing_deps"], "安裝引擎組件…")
        page._on_progress("whisper-tiny", 0, 0, "installing_deps")
        row = page.rows["whisper-tiny"]
        self.assertEqual(row["bar"].maximum(), 0)
        self.assertEqual(row["bar"].minimum(), 0)
        self.assertEqual(row["status"].text(), "安裝引擎組件…")
        self.assertEqual(row["status"].property("state"), "busy")

    def test_download_progress_unknown_total_is_indeterminate(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        page = win.models_page
        row = page.rows["whisper-tiny"]
        for total in (0, None, -536076796):
            page._on_progress("whisper-tiny", 7594, total, "downloading")
            self.assertEqual(row["bar"].minimum(), 0)
            self.assertEqual(row["bar"].maximum(), 0)
            text = row["status"].text()
            self.assertEqual(text, "下載緊…")
            self.assertNotIn("%", text)
            self.assertNotIn("759400", text)
            self.assertEqual(row["status"].property("state"), "busy")

    def test_download_progress_clamps_done_and_percentage(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        page = win.models_page
        row = page.rows["whisper-tiny"]
        page._on_progress("whisper-tiny", 200, 100, "downloading")
        self.assertEqual(row["status"].text(), "下載緊 100%…")
        self.assertNotIn("200%", row["status"].text())
        self.assertEqual(row["bar"].minimum(), 0)
        self.assertEqual(row["bar"].maximum(), 100)
        self.assertEqual(row["bar"].value(), 100)
        page._on_progress("whisper-tiny", -50, 100, "downloading")
        self.assertEqual(row["status"].text(), "下載緊 0%…")
        self.assertEqual(row["bar"].value(), 0)

    def test_download_progress_normal_percentage_and_range(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        page = win.models_page
        row = page.rows["whisper-tiny"]
        page._on_progress("whisper-tiny", 50, 200, "downloading")
        self.assertEqual(row["status"].text(), "下載緊 25%…")
        self.assertEqual(row["bar"].minimum(), 0)
        self.assertEqual(row["bar"].maximum(), 200)
        self.assertEqual(row["bar"].value(), 50)

    def test_download_progress_huge_total_keeps_bar_in_32bit_range(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        page = win.models_page
        row = page.rows["whisper-tiny"]
        total = 12_348_825_092
        page._on_progress("whisper-tiny", total // 2, total, "downloading")
        self.assertEqual(row["status"].text(), "下載緊 50%…")
        self.assertEqual(row["bar"].minimum(), 0)
        self.assertGreater(row["bar"].maximum(), 0)
        self.assertLessEqual(row["bar"].maximum(), 2**31 - 1)
        self.assertLessEqual(row["bar"].value(), row["bar"].maximum())

    def test_stage_statuses_never_show_percentage(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        page = win.models_page
        row = page.rows["whisper-tiny"]
        for status, expected in (
                ("resolving", "查緊 repo 資料…"),
                ("storing", "記錄緊去設定…")):
            page._on_progress("whisper-tiny", 7594, 0, status)
            self.assertEqual(row["status"].text(), expected)
            self.assertNotIn("%", row["status"].text())
            self.assertNotIn("759400", row["status"].text())
            self.assertEqual(row["bar"].maximum(), 0)

    def test_custom_repo_install_keeps_the_bottom_row_working(self):
        import paths
        import settings as settings_mod
        original = paths.user_models_dir
        paths.user_models_dir = lambda: self.tmp
        try:
            win = self._win()
            self.addCleanup(win.deleteLater)
            page = win.models_page
            self.assertTrue(page.repo_input.placeholderText())
            self.assertEqual(page.repo_button.text(), "安裝自訂 repo")
            page._backend = FakeBackend()
            page.repo_input.setText("openai/whisper-large-v3")
            page._install_custom()
            self.assertIn("whisper-large-v3", page.rows)
            for _ in range(100):
                _pump()
                import time
                time.sleep(0.02)
                if "whisper-large-v3" not in page.installing:
                    break
            self.assertNotIn("whisper-large-v3", page.installing)
            self.assertIsNotNone(
                settings_mod.installed_entry(win.cfg, "whisper-large-v3"))
        finally:
            paths.user_models_dir = original


class FakeRunKey:
    """The autostart accessor protocol (get/set/delete) over an in-memory dict."""

    def __init__(self):
        self.store = {}
        self.sets = 0
        self.deletes = 0

    def get(self, name):
        return self.store.get(name)

    def set(self, name, value):
        self.sets += 1
        self.store[name] = value

    def delete(self, name):
        self.deletes += 1
        self.store.pop(name, None)


class AutostartSwitchSaveTest(unittest.TestCase):
    """Ticket 02: the 開機自啟動 switch drives the Run key through save()."""

    def _win(self, tmp):
        from settings_gui import SettingsWindow
        win = SettingsWindow(os.path.join(tmp, "settings.json"))
        self.addCleanup(_flush_deleted_windows)
        self.addCleanup(win.deleteLater)
        return win

    def _fake_registry(self):
        key = FakeRunKey()
        original = autostart._default_registry
        autostart._default_registry = key
        self.addCleanup(setattr, autostart, "_default_registry", original)
        return key

    def _saved_cfg(self, tmp):
        with open(os.path.join(tmp, "settings.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_save_installs_run_key_and_persists_flag(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        tmp = tempfile.mkdtemp()
        key = self._fake_registry()
        try:
            win = self._win(tmp)
            win.general_page.autostart.setChecked(True)
            win.save()
            self.assertTrue(self._saved_cfg(tmp)["general"]["start_at_login"])
            self.assertEqual(key.store["WhisperTrad"], autostart._command_string())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_save_removes_run_key_when_switched_off(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        tmp = tempfile.mkdtemp()
        key = self._fake_registry()
        key.store["WhisperTrad"] = autostart._command_string()
        try:
            win = self._win(tmp)
            win.general_page.autostart.setChecked(False)
            win.save()
            self.assertFalse(self._saved_cfg(tmp)["general"]["start_at_login"])
            self.assertNotIn("WhisperTrad", key.store)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_saving_unchanged_never_touches_run_key(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        tmp = tempfile.mkdtemp()
        key = self._fake_registry()
        try:
            win = self._win(tmp)
            win.general_page.autostart.setChecked(False)
            win.save()
            self.assertEqual(key.sets, 0)
            self.assertEqual(key.deletes, 0)
            key.store["WhisperTrad"] = autostart._command_string()
            win.general_page.autostart.setChecked(True)
            win.save()
            self.assertEqual(key.sets, 0)
            self.assertEqual(key.deletes, 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_switch_reflects_applied_registry_state_on_open(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        tmp = tempfile.mkdtemp()
        key = self._fake_registry()
        key.store["WhisperTrad"] = autostart._command_string()
        try:
            win = self._win(tmp)
            self.assertTrue(win.general_page.autostart.isChecked())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_registry_failure_on_save_keeps_window_usable(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        tmp = tempfile.mkdtemp()

        class _Broken(FakeRunKey):
            def set(self, name, value):
                raise OSError("permission denied")

        original = autostart._default_registry
        autostart._default_registry = _Broken()
        self.addCleanup(setattr, autostart, "_default_registry", original)
        try:
            win = self._win(tmp)
            win.general_page.autostart.setChecked(True)
            win.save()
            self.assertTrue(self._saved_cfg(tmp)["general"]["start_at_login"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def _ensure_app():
    global _app
    app = QtCore.QCoreApplication.instance()
    if isinstance(app, QtWidgets.QApplication):
        return app
    if app is not None:
        import shiboken6
        shiboken6.delete(app)
    app = QtWidgets.QApplication([])
    _app = app
    return app


class DeliveryModePersistTest(unittest.TestCase):
    """揀完「逐字打字」閂窗就唔見咗: the 語言 page's 輸出方式 combo only had
    one save path — the 儲存 button on the 一般 page. Changing it and closing
    the window wrote nothing, so reopening always showed paste mode again.

    Ticket 01 contract: one window-level footer, visible on every tab, wired
    to SettingsWindow.save(); the change persists from whichever tab it was
    made on.
    """

    def _win(self, tmp):
        from settings_gui import SettingsWindow
        win = SettingsWindow(os.path.join(tmp, "settings.json"))
        self.addCleanup(_flush_deleted_windows)
        self.addCleanup(win.deleteLater)
        return win

    def _saved_cfg(self, tmp):
        with open(os.path.join(tmp, "settings.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_footer_save_button_is_reachable_from_the_dictation_tab(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        tmp = tempfile.mkdtemp()
        try:
            win = self._win(tmp)
            win.show()
            win.select_tab("dictation")
            _pump()
            self.assertTrue(win.save_button.isVisible())
            self.assertFalse(hasattr(win.language_page, "save_button"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_footer_save_button_persists_type_mode_from_dictation_tab(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        tmp = tempfile.mkdtemp()
        try:
            win = self._win(tmp)
            win.select_tab("dictation")
            win.language_page.output.setCurrentIndex(1)  # 逐字打字
            self.assertTrue(win.save_button.isEnabled())
            with mock.patch.object(settings_gui.autostart, "apply_intent"), \
                    mock.patch.object(settings_gui.InfoBar, "success"):
                win.save_button.click()
            self.assertEqual(self._saved_cfg(tmp)["delivery_mode"], "type")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_type_mode_survives_close_and_reopen(self):
        """The user flow: change 輸出方式 -> close -> reopen shows 逐字打字."""
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        tmp = tempfile.mkdtemp()
        try:
            win = self._win(tmp)
            win.language_page.output.setCurrentIndex(1)
            with mock.patch.object(settings_gui.autostart, "apply_intent"), \
                    mock.patch.object(settings_gui.InfoBar, "success"):
                win.save_button.click()
            win.close()
            reopened = self._win(tmp)
            self.assertEqual(reopened.language_page.output.currentIndex(), 1)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class EveryEditablePageSaveTest(unittest.TestCase):
    """The 語言-page trap generalised: a page without its own 儲存 button
    silently drops edits when the window closes.

    Ticket 01: the per-page buttons are gone; the single window-level footer
    is visible and clickable from every one of the four tabs and still calls
    SettingsWindow.save()."""

    def _win(self, tmp):
        from settings_gui import SettingsWindow
        win = SettingsWindow(os.path.join(tmp, "settings.json"))
        self.addCleanup(_flush_deleted_windows)
        self.addCleanup(win.deleteLater)
        return win

    def _saved_cfg(self, tmp):
        with open(os.path.join(tmp, "settings.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_every_tab_shows_the_same_enabled_footer_after_an_edit(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        tmp = tempfile.mkdtemp()
        try:
            win = self._win(tmp)
            win.show()
            _pump()
            win.language_page.output.setCurrentIndex(1)  # any tab's edit
            for key in ("dictation", "recording", "model", "appearance"):
                win.select_tab(key)
                _pump()
                self.assertTrue(win.save_button.isVisible(), key)
                self.assertTrue(win.revert_button.isVisible(), key)
                self.assertTrue(win.save_button.isEnabled(), key)
                self.assertTrue(win.revert_button.isEnabled(), key)
                self.assertEqual(win.dirty_label.text(), "有未儲存嘅改動")
            for page_name in ("recording_page", "hotkey_page",
                              "language_page", "model_page",
                              "appearance_page"):
                page = getattr(win, page_name)
                self.assertFalse(
                    hasattr(page, "save_button"),
                    "%s must not carry its own confirm button" % page_name)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_footer_save_button_persists_compute_device_from_model_tab(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        tmp = tempfile.mkdtemp()
        try:
            win = self._win(tmp)
            win.select_tab("model")
            win.model_page.compute.setCurrentText("cpu")
            with mock.patch.object(settings_gui.autostart, "apply_intent"), \
                    mock.patch.object(settings_gui.InfoBar, "success"):
                win.save_button.click()
            self.assertEqual(self._saved_cfg(tmp)["model"]["device"], "cpu")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class SettingsLayoutSmokeTest(unittest.TestCase):
    """Offscreen layout invariants for the control-centre shell (ticket 01).

    No pixel/font assertions: only the public tab/footer handles, which
    widget is current, and the sizeHint/scroll-area bounds.
    """

    TABS = [("dictation", "聽寫"), ("recording", "錄音"),
            ("model", "模型"), ("appearance", "外觀")]

    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(_flush_deleted_windows)

    def _win(self):
        from settings_gui import SettingsWindow
        return SettingsWindow(os.path.join(self.tmp, "settings.json"))

    def _saved_cfg(self):
        path = os.path.join(self.tmp, "settings.json")
        if not os.path.exists(path):
            return {}
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def test_window_is_a_control_centre_shell_without_sidebar(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        self.assertIsInstance(win, QtWidgets.QWidget)
        self.assertFalse(hasattr(win, "navigationInterface"))
        self.assertFalse(hasattr(win, "navigation_panel"))
        self.assertEqual(win.objectName(), "SettingsWindow")
        rail_names = {"NavigationPanel", "NavigationInterface",
                      "NavigationWidget"}
        for child in win.findChildren(QtWidgets.QWidget):
            self.assertNotIn(child.objectName(), rail_names)
        # top bar: brand + four pills, with the first tab active
        self.assertTrue(win.top_bar.isVisibleTo(win))
        self.assertEqual(win.brand_label.text(), "WhisperTrad")
        self.assertEqual(list(win.tabs), [k for k, _ in self.TABS])
        self.assertEqual([win.tabs[k].text() for k, _ in self.TABS],
                         [t for _, t in self.TABS])
        self.assertTrue(win.tabs["dictation"].isChecked())
        self.assertFalse(win.tabs["model"].isChecked())

    def test_four_pill_tabs_switch_the_stacked_content(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        self.assertIsInstance(win.tab_stack, QtWidgets.QStackedWidget)
        self.assertEqual(len(win.tab_pages), 4)
        self.assertIs(win.tab_stack.currentWidget(),
                      win.tab_pages["dictation"])
        for key, _label in self.TABS:
            win.tabs[key].click()
            _pump()
            self.assertIs(win.tab_stack.currentWidget(), win.tab_pages[key])
            self.assertEqual(win.current_tab, key)
            for other, _ in self.TABS:
                self.assertEqual(win.tabs[other].isChecked(), other == key)
            self.assertEqual(win.tabs[key].accessibleName(), win.tabs[key].text())
        win.select_tab("appearance")
        self.assertIs(win.tab_stack.currentWidget(),
                      win.tab_pages["appearance"])
        self.assertTrue(win.tabs["appearance"].isChecked())

    def test_every_tab_scrolls_and_window_size_is_bounded(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        self.assertEqual((win.width(), win.height()), (1000, 700))
        self.assertEqual(win.minimumWidth(), 940)
        self.assertEqual(win.minimumHeight(), 640)
        for key, _ in self.TABS:
            tab = win.tab_pages[key]
            scroll = tab.scroll
            self.assertIsInstance(scroll, QtWidgets.QScrollArea)
            self.assertTrue(scroll.widgetResizable())
            self.assertIs(scroll.widget(), tab.content)
            self.assertTrue(scroll.isAncestorOf(tab.content))
        self.assertLess(win.sizeHint().height(), 900)
        win.show()
        _pump()
        self.assertLess(win.sizeHint().height(), 900)
        self.assertEqual(win.height(), 700)

    def test_single_window_footer_starts_clean_and_disabled(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.show()
        _pump()
        self.assertEqual(win.save_button.text(), "儲存變更 →")
        self.assertEqual(win.revert_button.text(), "還原變更")
        self.assertEqual(win.dirty_label.text(), "所有改動已儲存")
        self.assertFalse(win.save_button.isEnabled())
        self.assertFalse(win.revert_button.isEnabled())
        self.assertTrue(win.save_button.isVisible())
        self.assertTrue(win.revert_button.isVisible())
        self.assertTrue(win.dirty_label.isVisible())
        # one footer for the whole window, outside the tab stack
        self.assertFalse(win.tab_stack.isAncestorOf(win.save_button))
        self.assertFalse(win.tab_stack.isAncestorOf(win.revert_button))
        self.assertFalse(win.tab_stack.isAncestorOf(win.dirty_label))
        self.assertEqual(
            win.findChildren(QtWidgets.QPushButton, "SaveButton"),
            [win.save_button])
        for key, _ in self.TABS:
            win.select_tab(key)
            _pump()
            self.assertTrue(win.save_button.isVisible())
            self.assertTrue(win.revert_button.isVisible())
            self.assertTrue(win.dirty_label.isVisible())
        for page_name in ("general_page", "appearance_page", "recording_page",
                          "hotkey_page", "language_page", "model_page",
                          "models_page"):
            self.assertFalse(
                hasattr(getattr(win, page_name), "save_button"),
                "%s must not carry a per-page save button" % page_name)

    def test_top_bar_status_word_follows_dirty_state(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.show()
        _pump()
        label = win.top_status_label
        self.assertEqual(label.objectName(), "TopStatus")
        self.assertTrue(label.accessibleName().strip())
        self.assertTrue(win.top_bar.isAncestorOf(label))
        layout = win.top_bar.layout()
        self.assertIs(layout.itemAt(layout.count() - 1).widget(), label)
        self.assertGreater(label.mapTo(win.top_bar, QtCore.QPoint(0, 0)).x(),
                           win.top_bar.width() // 2)
        self.assertEqual(label.text(), "● 準備好")
        tokens = win._tokens
        self.assertIn("QLabel#TopStatus { color: %s;" % tokens["success"],
                      win.styleSheet())
        # any unsaved edit flips the top-bar word and its token colour
        win.language_page.output.setCurrentIndex(1)
        self.assertIn("未儲存", label.text())
        self.assertEqual(label.property("dirty"), "true")
        self.assertIn('QLabel#TopStatus[dirty="true"] { color: %s; }'
                      % tokens["accent_text"], win.styleSheet())
        self._save_quietly(win)
        self.assertEqual(label.text(), "● 準備好")
        self.assertEqual(label.property("dirty"), "false")
        # ... and revert does the same
        win.language_page.output.setCurrentIndex(0)
        self.assertIn("未儲存", label.text())
        win.revert_button.click()
        self.assertEqual(label.text(), "● 準備好")
        self.assertEqual(label.property("dirty"), "false")

    # ---- dirty / save / revert lifecycle ---------------------------------

    def _save_quietly(self, win):
        with mock.patch.object(settings_gui.autostart, "apply_intent"), \
                mock.patch.object(settings_gui.InfoBar, "success"):
            return win.save()

    def test_control_change_enables_footer_and_save_disables_it_again(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.show()
        _pump()
        self.assertFalse(win.save_button.isEnabled())
        win.select_tab("dictation")
        win.language_page.output.setCurrentIndex(1)  # 逐字打字
        self.assertTrue(win.save_button.isEnabled())
        self.assertTrue(win.revert_button.isEnabled())
        self.assertEqual(win.dirty_label.text(), "有未儲存嘅改動")
        self._save_quietly(win)
        self.assertFalse(win.save_button.isEnabled())
        self.assertFalse(win.revert_button.isEnabled())
        self.assertEqual(win.dirty_label.text(), "所有改動已儲存")
        self.assertEqual(self._saved_cfg()["delivery_mode"], "type")

    def test_edit_on_any_tab_marks_the_single_footer_dirty(self):
        def edit_device(w):
            # works even on a machine with no input devices listed
            device = w.recording_page.device
            device.addItem("__probe_mic__")
            device.setCurrentIndex(device.count() - 1)

        edits = [
            ("recording", edit_device),
            ("model", lambda w: w.model_page.compute.setCurrentText("cpu")),
            ("appearance", lambda w: w.appearance_page.theme.setCurrentText(
                "dark")),
            ("dictation", lambda w: w.language_page.trad.setChecked(
                not w.language_page.trad.isChecked())),
        ]
        for index, (tab, mutate) in enumerate(edits):
            # a fresh path per tab: the store is process-wide per file
            sub = os.path.join(self.tmp, "edit-%d" % index)
            os.makedirs(sub, exist_ok=True)
            from settings_gui import SettingsWindow
            win = SettingsWindow(os.path.join(sub, "settings.json"))
            self.addCleanup(win.deleteLater)
            self.assertFalse(win.save_button.isEnabled(), tab)
            win.select_tab(tab)
            mutate(win)
            self.assertTrue(win.save_button.isEnabled(), tab)
            self.assertEqual(win.dirty_label.text(), "有未儲存嘅改動", tab)
            self._save_quietly(win)
            self.assertFalse(win.save_button.isEnabled(), tab)

    def test_unsaved_edit_and_dirty_state_survive_tab_switches(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.show()
        win.select_tab("dictation")
        win.language_page.output.setCurrentIndex(1)
        for key in ("recording", "model", "appearance", "dictation"):
            win.select_tab(key)
            _pump()
            self.assertEqual(win.language_page.output.currentIndex(), 1)
            self.assertEqual(win.dirty_label.text(), "有未儲存嘅改動")
            self.assertTrue(win.save_button.isEnabled())
        self.assertEqual(self._saved_cfg().get("delivery_mode", "paste"), "paste")

    def test_revert_restores_last_saved_values_and_clears_dirty(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.select_tab("dictation")
        original_output = win.language_page.output.currentIndex()
        original_trad = win.language_page.trad.isChecked()
        win.language_page.output.setCurrentIndex(1)
        win.language_page.trad.setChecked(not original_trad)
        win.select_tab("model")
        win.model_page.compute.setCurrentText("cpu")
        win.select_tab("appearance")
        win.appearance_page.theme.setCurrentText("dark")
        self.assertTrue(win.save_button.isEnabled())
        win.revert_button.click()
        self.assertEqual(win.language_page.output.currentIndex(),
                         original_output)
        self.assertEqual(win.language_page.trad.isChecked(), original_trad)
        self.assertNotEqual(win.model_page.compute.currentText(), "cpu")
        self.assertNotEqual(win.appearance_page.theme.currentText(), "dark")
        self.assertFalse(win.save_button.isEnabled())
        self.assertFalse(win.revert_button.isEnabled())
        self.assertEqual(win.dirty_label.text(), "所有改動已儲存")
        self.assertNotIn("delivery_mode", self._saved_cfg())

    def test_ctrl_s_activates_the_window_save(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.show()
        _pump()
        win.language_page.output.setCurrentIndex(1)
        self.assertTrue(win.save_button.isEnabled())
        with mock.patch.object(settings_gui.autostart, "apply_intent"), \
                mock.patch.object(settings_gui.InfoBar, "success"):
            win._save_shortcut.activated.emit()
        self.assertEqual(self._saved_cfg()["delivery_mode"], "type")
        self.assertFalse(win.save_button.isEnabled())
        self.assertEqual(win._save_shortcut.key().toString(), "Ctrl+S")
        # only one shortcut, on the window (works from any tab)
        self.assertIs(win._save_shortcut.parent(), win)

    def test_close_with_dirty_changes_asks_save_discard_cancel(self):
        from PySide6 import QtGui
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.language_page.output.setCurrentIndex(1)
        self.assertTrue(win.is_dirty())

        def answer(choice):
            box = mock.Mock()
            box.StandardButton.Save = QtWidgets.QMessageBox.StandardButton.Save
            box.StandardButton.Discard = QtWidgets.QMessageBox.StandardButton.Discard
            box.StandardButton.Cancel = QtWidgets.QMessageBox.StandardButton.Cancel
            box.warning.return_value = choice
            return box

        # Cancel: stays open, nothing written, still dirty
        cancel = QtWidgets.QMessageBox.StandardButton.Cancel
        box = answer(cancel)
        event = QtGui.QCloseEvent()
        with mock.patch.object(settings_gui.QtWidgets.QMessageBox, "warning",
                               box.warning):
            win.closeEvent(event)
        self.assertFalse(event.isAccepted())
        self.assertTrue(win.is_dirty())
        self.assertNotIn("delivery_mode", self._saved_cfg())
        # the three choices were offered
        args, kwargs = box.warning.call_args
        buttons = args[3]
        self.assertTrue(buttons & QtWidgets.QMessageBox.StandardButton.Save)
        self.assertTrue(buttons & QtWidgets.QMessageBox.StandardButton.Discard)
        self.assertTrue(buttons & QtWidgets.QMessageBox.StandardButton.Cancel)

        # Discard: closes, writes nothing
        box = answer(QtWidgets.QMessageBox.StandardButton.Discard)
        event = QtGui.QCloseEvent()
        with mock.patch.object(settings_gui.QtWidgets.QMessageBox, "warning",
                               box.warning):
            win.closeEvent(event)
        self.assertTrue(event.isAccepted())
        self.assertNotIn("delivery_mode", self._saved_cfg())

        # Save: closes and persists
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.language_page.output.setCurrentIndex(1)
        box = answer(QtWidgets.QMessageBox.StandardButton.Save)
        event = QtGui.QCloseEvent()
        with mock.patch.object(settings_gui.QtWidgets.QMessageBox, "warning",
                               box.warning), \
                mock.patch.object(settings_gui.autostart, "apply_intent"), \
                mock.patch.object(settings_gui.InfoBar, "success"):
            win.closeEvent(event)
        self.assertTrue(event.isAccepted())
        self.assertEqual(self._saved_cfg()["delivery_mode"], "type")

    def test_close_without_changes_does_not_prompt(self):
        from PySide6 import QtGui
        win = self._win()
        self.addCleanup(win.deleteLater)
        event = QtGui.QCloseEvent()
        with mock.patch.object(settings_gui.QtWidgets.QMessageBox, "warning",
                               side_effect=AssertionError("must not prompt")):
            win.closeEvent(event)
        self.assertTrue(event.isAccepted())

    def test_accent_picker_change_marks_dirty_and_saves_the_new_colour(self):
        from PySide6 import QtGui
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.select_tab("appearance")
        win.appearance_page.accent_button.setColor(QtGui.QColor("#FF8800"))
        self.assertTrue(win.save_button.isEnabled())
        self._save_quietly(win)
        self.assertEqual(self._saved_cfg()["ui"]["accent"], "#FF8800")
        self.assertFalse(win.save_button.isEnabled())
        # revert brings the saved accent back
        win.appearance_page.accent_button.setColor(QtGui.QColor("#112233"))
        self.assertTrue(win.save_button.isEnabled())
        win.revert_button.click()
        self.assertEqual(win.appearance_page.accent_button.color.name().upper(),
                         "#FF8800")
        self.assertFalse(win.save_button.isEnabled())

    def test_hotkey_capture_change_marks_dirty_and_round_trips(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        new_combo = {"ctrl": True, "alt": False, "shift": True, "win": False,
                     "vk": 0x41}
        win.hotkey_page.hotkey.set_combo(new_combo)
        self.assertTrue(win.save_button.isEnabled())
        self._save_quietly(win)
        self.assertEqual(self._saved_cfg()["hotkey"], new_combo)
        reopened = self._win()
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.hotkey_page.hotkey.combo(), new_combo)
        self.assertFalse(reopened.save_button.isEnabled())

    def test_theme_change_round_trips_and_applies(self):
        self.addCleanup(settings_gui.setTheme, settings_gui.Theme.LIGHT)
        self.addCleanup(settings_gui.setThemeColor, "#22D2FF")
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.appearance_page.theme.setCurrentText("dark")
        self.assertTrue(win.save_button.isEnabled())
        self._save_quietly(win)
        self.assertEqual(self._saved_cfg()["ui"]["theme"], "dark")
        reopened = self._win()
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.appearance_page.theme.currentText(), "dark")
        self.assertFalse(reopened.save_button.isEnabled())
        # shell palette follows the theme token set
        dark = settings_gui._palette(True, "#22D2FF")
        self.assertEqual(dark["canvas"], "#0B1220")
        self.assertIn(dark["canvas"], reopened.styleSheet())


class DictationDashboardTest(unittest.TestCase):
    """Ticket 02: the 聽寫 tab is a Variant-B 2-col × 3-row tile dashboard."""

    CAPTIONS = ["聽寫熱鍵", "麥克風", "語言", "簡體 → 香港繁體",
                "輸出方式", "目前模型"]
    INITIAL_VALUES = ["Ctrl + Win", "預設麥克風", "自動偵測", "開",
                      "貼上 (Ctrl+V)", "SenseVoiceSmall"]

    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(_flush_deleted_windows)

    def _win(self):
        from settings_gui import SettingsWindow
        return SettingsWindow(os.path.join(self.tmp, "settings.json"))

    def _saved_cfg(self):
        with open(os.path.join(self.tmp, "settings.json"), encoding="utf-8") as f:
            return json.load(f)

    def _save_quietly(self, win):
        with mock.patch.object(settings_gui.autostart, "apply_intent"), \
                mock.patch.object(settings_gui.InfoBar, "success"):
            return win.save()

    # ---- the six tiles / the grid -----------------------------------------

    def test_dictation_tab_has_six_tiles_with_caption_value_helper(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.select_tab("dictation")
        dash = win.dictation_page
        self.assertEqual(len(dash.tiles), 6)
        self.assertEqual([t.caption_text() for t in dash.tiles], self.CAPTIONS)
        self.assertEqual([t.value_text() for t in dash.tiles],
                         self.INITIAL_VALUES)
        self.assertTrue(all(t.helper_text().strip() for t in dash.tiles))
        # 2-col × 3-row grid positions, equal column stretch, 14px gaps
        grid = dash.tile_grid.grid
        positions = []
        for tile in dash.tiles:
            idx = grid.indexOf(tile)
            self.assertGreaterEqual(idx, 0)
            row, col, rowspan, colspan = grid.getItemPosition(idx)
            positions.append((row, col))
            self.assertEqual((rowspan, colspan), (1, 1))
        self.assertEqual(positions,
                         [(0, 0), (0, 1), (1, 0), (1, 1), (2, 0), (2, 1)])
        self.assertEqual(grid.horizontalSpacing(), 14)
        self.assertEqual(grid.verticalSpacing(), 14)
        self.assertEqual(grid.columnStretch(0), grid.columnStretch(1))
        # tile padding 22px × 18px and the accepted 16px radius rule
        margins = dash.tiles[0].body.contentsMargins()
        self.assertEqual((margins.left(), margins.top(),
                          margins.right(), margins.bottom()), (22, 18, 22, 18))
        self.assertIn("border-radius: 16px", win.styleSheet())
        # equal widths per column and equal heights per row
        win.show()
        _pump()
        for i in (0, 2, 4):
            self.assertEqual(dash.tiles[i].width(), dash.tiles[i + 1].width())
            self.assertEqual(dash.tiles[i].height(), dash.tiles[i + 1].height())

    def test_every_tile_label_is_token_styled(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        allowed = {"TileCaption", "TileValue", "TileValueCompact",
                   "TileHelper", "TileHelperSuccess", "KeyCap",
                   "KeyCapPlus", "KeyCapPrompt"}
        for tile in win.dictation_page.tiles:
            labels = tile.findChildren(QtWidgets.QLabel)
            self.assertTrue(labels)
            for label in labels:
                if not label.objectName():
                    # qfluentwidgets' own SwitchButton label (Fluent-styled)
                    self.assertIsInstance(label.parent(), settings_gui.SwitchButton)
                    continue
                self.assertIn(label.objectName(), allowed)
                self.assertIn("QLabel#%s" % label.objectName(), win.styleSheet())
        # the three text layers are all non-empty on every tile
        for tile in win.dictation_page.tiles:
            self.assertTrue(tile.caption_label.text())
            self.assertTrue(tile.value_text())
            self.assertTrue(tile.helper_label.text())

    def test_tile_palette_tokens_dark_and_light(self):
        from settings_gui import _palette, _tile_stylesheet
        dark = _palette(True, "#22D2FF")
        self.assertEqual(dark["canvas"], "#0B1220")
        self.assertEqual(dark["surface"], "#141D2E")
        self.assertEqual(dark["border"], "#2B3B53")
        self.assertEqual(dark["text"], "#F1F5F9")
        self.assertEqual(dark["caption"], "#7E8DA5")
        self.assertEqual(dark["accent"], "#22D2FF")
        self.assertEqual(dark["success"], "#6EE7B7")
        light = _palette(False, "#22D2FF")
        self.assertEqual(light["canvas"], "#F3F4F7")
        self.assertEqual(light["surface"], "#FFFFFF")
        self.assertEqual(light["border"], "#DDE1E8")
        self.assertEqual(light["text"], "#111827")
        self.assertEqual(light["caption"], "#6B7280")
        # all QSS colours come from the palette token dict (no stray hex)
        import re
        for tokens in (dark, light):
            qss = _tile_stylesheet(tokens)
            hexes = set(re.findall(r"#[0-9A-Fa-f]{6}", qss))
            pool = {v.upper() for v in tokens.values()
                    if isinstance(v, str) and v.startswith("#")}
            self.assertTrue(hexes <= pool, hexes - pool)
        # accent follows ui.accent
        self.assertEqual(_palette(True, "#FF8800")["accent"], "#FF8800")
        self.assertIn("#FF8800", _tile_stylesheet(_palette(True, "#FF8800")))

    def test_window_tile_stylesheet_follows_the_saved_theme(self):
        self.addCleanup(settings_gui.setTheme, settings_gui.Theme.LIGHT)
        self.addCleanup(settings_gui.setThemeColor, "#22D2FF")
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.appearance_page.theme.setCurrentText("dark")
        self._save_quietly(win)
        self.assertIn("#141D2E", win.styleSheet())
        self.assertIn("#7E8DA5", win.styleSheet())
        win.appearance_page.theme.setCurrentText("light")
        self._save_quietly(win)
        self.assertIn("#FFFFFF", win.styleSheet())
        self.assertIn("#6B7280", win.styleSheet())

    # ---- language / output / trad ----------------------------------------

    def test_language_tile_friendly_display_and_internal_roundtrip(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        language = win.language_page.language
        self.assertEqual(
            [language.itemText(i) for i in range(language.count())],
            ["自動偵測", "廣東話", "中文（簡體）", "中文（繁體）", "English"])
        self.assertEqual(
            [language.itemData(i) for i in range(language.count())],
            ["auto", "yue", "zh-CN", "zh-TW", "en"])
        self.assertEqual(language.currentText(), "auto")  # internal value
        self.assertEqual(language.currentData(), "auto")
        self.assertEqual(win.dictation_page.language_tile.value_text(), "自動偵測")
        language.setCurrentText("yue")
        self.assertEqual(win.dictation_page.language_tile.value_text(), "廣東話")
        self.assertEqual(win.dirty_label.text(), "有未儲存嘅改動")
        self.assertTrue(win.save_button.isEnabled())
        self._save_quietly(win)
        self.assertEqual(self._saved_cfg()["language"], "yue")
        reopened = self._win()
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.language_page.language.currentText(), "yue")
        self.assertEqual(reopened.dictation_page.language_tile.value_text(),
                         "廣東話")
        self.assertFalse(reopened.save_button.isEnabled())

    def test_output_and_trad_changes_update_tiles_and_roundtrip(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        self.assertEqual(win.dictation_page.output_tile.value_text(),
                         "貼上 (Ctrl+V)")
        output = win.language_page.output
        output.setCurrentIndex(1)
        self.assertEqual(output.currentData(), "type")
        self.assertEqual(win.dictation_page.output_tile.value_text(), "逐字打字")
        self.assertTrue(win.save_button.isEnabled())
        trad = win.language_page.trad
        self.assertEqual(win.dictation_page.trad_tile.value_text(), "開")
        self.assertEqual(trad.getOnText(), "開")
        self.assertEqual(trad.getOffText(), "關")
        trad.setChecked(False)
        self.assertEqual(win.dictation_page.trad_tile.value_text(), "關")
        self.assertEqual(trad.getText(), "關")
        self.assertEqual(win.dirty_label.text(), "有未儲存嘅改動")
        self._save_quietly(win)
        cfg = self._saved_cfg()
        self.assertEqual(cfg["delivery_mode"], "type")
        self.assertFalse(cfg["convert_to_traditional"])
        reopened = self._win()
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.language_page.output.currentIndex(), 1)
        self.assertEqual(reopened.dictation_page.output_tile.value_text(),
                         "逐字打字")
        self.assertEqual(reopened.dictation_page.trad_tile.value_text(), "關")
        self.assertFalse(reopened.save_button.isEnabled())

    def test_tile_choice_menu_picks_friendly_value(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        tile = win.dictation_page.language_tile
        actions = tile._menu.actions()
        self.assertEqual([a.text().strip() for a in actions],
                         ["✓ 自動偵測", "廣東話", "中文（簡體）", "中文（繁體）",
                          "English"])
        actions[1].trigger()
        self.assertEqual(tile.value_text(), "廣東話")
        self.assertEqual(win.language_page.language.currentText(), "yue")
        self.assertTrue(win.save_button.isEnabled())
        self.assertTrue(actions[1].text().startswith("✓"))

    def test_revert_restores_tile_text(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.language_page.output.setCurrentIndex(1)
        win.language_page.trad.setChecked(False)
        win.language_page.language.setCurrentIndex(1)
        self.assertEqual(win.dictation_page.output_tile.value_text(), "逐字打字")
        self.assertEqual(win.dictation_page.trad_tile.value_text(), "關")
        self.assertEqual(win.dictation_page.language_tile.value_text(), "廣東話")
        win.revert_button.click()
        self.assertEqual(win.dictation_page.output_tile.value_text(),
                         "貼上 (Ctrl+V)")
        self.assertEqual(win.dictation_page.trad_tile.value_text(), "開")
        self.assertEqual(win.dictation_page.language_tile.value_text(), "自動偵測")
        self.assertFalse(win.save_button.isEnabled())

    # ---- hotkey ------------------------------------------------------------

    def test_hotkey_tile_shows_keycaps_and_set_combo_updates_it(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        hot = win.hotkey_page.hotkey
        tile = win.dictation_page.hotkey_tile
        self.assertEqual(hot.keycap_texts(), ["Ctrl", "Win"])
        self.assertEqual(tile.value_text(), "Ctrl + Win")
        new_combo = {"ctrl": True, "alt": False, "shift": True, "win": False,
                     "vk": 0x41}
        hot.set_combo(new_combo)
        self.assertEqual(hot.keycap_texts(), ["Ctrl", "Shift", "A"])
        self.assertEqual(tile.value_text(), "Ctrl + Shift + A")
        self.assertTrue(win.save_button.isEnabled())
        self._save_quietly(win)
        self.assertEqual(self._saved_cfg()["hotkey"], new_combo)
        reopened = self._win()
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.hotkey_page.hotkey.keycap_texts(),
                         ["Ctrl", "Shift", "A"])
        self.assertEqual(reopened.dictation_page.hotkey_tile.value_text(),
                         "Ctrl + Shift + A")

    def test_hotkey_change_action_enters_capture_and_a_new_chord_updates_tile(self):
        from PySide6.QtTest import QTest
        win = self._win()
        self.addCleanup(win.deleteLater)
        hot = win.hotkey_page.hotkey
        tile = win.dictation_page.hotkey_tile
        tile.action_button.click()
        self.assertTrue(hot._capturing)
        self.assertEqual(tile.value_text(), "㩒新組合…")
        self.assertEqual(hot.keycap_texts(), [])
        QTest.keyClick(hot, QtCore.Qt.Key.Key_A,
                       QtCore.Qt.KeyboardModifier.ControlModifier
                       | QtCore.Qt.KeyboardModifier.ShiftModifier)
        self.assertFalse(hot._capturing)
        self.assertEqual(hot.combo()["vk"], 0x41)
        self.assertTrue(hot.combo()["ctrl"])
        self.assertTrue(hot.combo()["shift"])
        self.assertEqual(tile.value_text(), "Ctrl + Shift + A")
        self.assertEqual(hot.keycap_texts(), ["Ctrl", "Shift", "A"])
        self.assertTrue(win.save_button.isEnabled())

    def test_hotkey_modifier_only_chord_capture_uses_qt6_key_codes(self):
        from PySide6.QtTest import QTest
        win = self._win()
        self.addCleanup(win.deleteLater)
        hot = win.hotkey_page.hotkey
        hot.start_capture()
        QTest.keyPress(hot, QtCore.Qt.Key.Key_Control)
        QTest.keyPress(hot, QtCore.Qt.Key.Key_Meta)
        QTest.keyRelease(hot, QtCore.Qt.Key.Key_Meta)
        QTest.keyRelease(hot, QtCore.Qt.Key.Key_Control)
        self.assertFalse(hot._capturing)
        self.assertEqual(hot.combo(), {"ctrl": True, "alt": False, "shift": False,
                                       "win": True, "vk": 0x5B})
        self.assertEqual(hot.keycap_texts(), ["Ctrl", "Win"])

    def test_hotkey_capture_keeps_ctrl_end_as_a_base_key(self):
        from PySide6.QtTest import QTest
        win = self._win()
        self.addCleanup(win.deleteLater)
        hot = win.hotkey_page.hotkey
        hot.start_capture()
        QTest.keyPress(hot, QtCore.Qt.Key.Key_End,
                       QtCore.Qt.KeyboardModifier.ControlModifier)
        self.assertFalse(hot._capturing)
        self.assertEqual(hot.combo(), {"ctrl": True, "alt": False,
                                       "shift": False, "win": False,
                                       "vk": 0x23})  # VK_END
        self.assertEqual(hot.keycap_texts(), ["Ctrl", "End"])

    def test_hotkey_capture_ctrl_return_maps_to_vk_return(self):
        from PySide6.QtTest import QTest
        win = self._win()
        self.addCleanup(win.deleteLater)
        hot = win.hotkey_page.hotkey
        hot.start_capture()
        QTest.keyPress(hot, QtCore.Qt.Key.Key_Return,
                       QtCore.Qt.KeyboardModifier.ControlModifier)
        self.assertFalse(hot._capturing)
        self.assertTrue(hot.combo()["ctrl"])
        self.assertEqual(hot.combo()["vk"], 0x0D)  # VK_RETURN
        self.assertEqual(hot.keycap_texts(), ["Ctrl", "Return"])

    # ---- mic tile ----------------------------------------------------------

    def test_mic_tile_shows_device_bars_and_triggers_test_mic(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        tile = win.dictation_page.mic_tile
        self.assertEqual(tile.value_text(), "預設麥克風")
        device = win.recording_page.device
        device.addItem("__probe_mic__")
        device.setCurrentIndex(device.count() - 1)
        self.assertEqual(tile.value_text(), "__probe_mic__")
        self.assertTrue(win.save_button.isEnabled())
        bars = win.dictation_page.bars
        self.assertIsInstance(bars, settings_gui._LevelBars)
        win.recording_page.meter.setValue(73)
        self.assertEqual(bars.level(), 73)
        self.assertEqual(win.dictation_page.mic_action.text(), "試咪 →")
        with mock.patch.object(win, "test_mic") as mocked:
            win.dictation_page.mic_action.click()
        mocked.assert_called_once_with()

    # ---- current-model tile ------------------------------------------------

    def test_model_tile_reflects_model_and_compute_and_switches_to_model_tab(self):
        from PySide6.QtTest import QTest
        win = self._win()
        self.addCleanup(win.deleteLater)
        tile = win.dictation_page.model_tile
        self.assertEqual(tile.value_text(), "SenseVoiceSmall")
        self.assertEqual(tile.helper_text(), "CUDA · auto · 本機")
        win.model_page.compute.setCurrentText("cpu")
        self.assertEqual(tile.helper_text(), "CPU · int8 · 本機")
        self.assertNotIn("CUDA", tile.helper_text())
        idx = win.model_page.model.findData("whisper-large-v2-cantonese")
        self.assertGreaterEqual(idx, 0)
        win.model_page.model.setCurrentIndex(idx)
        self.assertEqual(tile.value_text(), "Whisper large-v2 (Cantonese)")
        # clicking the tile body goes to the 模型 tab
        win.show()
        win.select_tab("dictation")
        _pump()
        QTest.mouseClick(tile, QtCore.Qt.MouseButton.LeftButton,
                         QtCore.Qt.KeyboardModifier.NoModifier,
                         QtCore.QPoint(tile.width() // 2, tile.height() // 2))
        self.assertEqual(win.current_tab, "model")
        self.assertIs(win.tab_stack.currentWidget(), win.tab_pages["model"])
        # its accent inline action does the same (keyboard reachable path)
        win.select_tab("dictation")
        _pump()
        tile.action_button.click()
        self.assertEqual(win.current_tab, "model")
        self.assertEqual(tile.cursor().shape(),
                         QtCore.Qt.CursorShape.PointingHandCursor)


class AppearanceTabTest(unittest.TestCase):
    """Ticket 05: 外觀 is three Variant-B tiles; theme/accent live-apply."""

    CAPTIONS = ["主題", "強調色", "開機自啟動"]

    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        # qfluentwidgets theme/accent are process-wide: put the light/default
        # baseline back for the other test classes. Flush deleted windows
        # after win.deleteLater() (LIFO: registered before theme reset so the
        # reset runs on an empty styleSheetManager).
        self.addCleanup(settings_gui.setThemeColor, settings_gui.BRAND_ACCENT)
        self.addCleanup(settings_gui.setTheme, settings_gui.Theme.LIGHT)
        self.addCleanup(_flush_deleted_windows)

    def _path(self, sub="settings.json"):
        d = os.path.dirname(os.path.join(self.tmp, sub))
        os.makedirs(d, exist_ok=True)
        return os.path.join(self.tmp, sub)

    def _win(self, sub="settings.json"):
        return settings_gui.SettingsWindow(self._path(sub))

    def _saved_cfg(self, sub="settings.json"):
        with open(self._path(sub), encoding="utf-8") as f:
            return json.load(f)

    def _save_quietly(self, win):
        with mock.patch.object(settings_gui.autostart, "apply_intent"), \
                mock.patch.object(settings_gui.InfoBar, "success"):
            return win.save()

    # ---- the three tiles in the Variant-B language -------------------------

    def test_appearance_tab_has_theme_accent_and_autostart_tiles(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.show()
        win.select_tab("appearance")
        _pump()
        ap = win.appearance_page
        tab = win.tab_pages["appearance"]
        # the tab is the rebuilt tile page, not the old two-card _Page stack
        self.assertIsInstance(ap, QtWidgets.QWidget)
        self.assertTrue(tab.content.isAncestorOf(ap))
        self.assertEqual(tab.column.count(), 2)  # page + stretch only
        self.assertNotIsInstance(win.general_page, QtWidgets.QWidget)

        # _PageHeader: 外觀 + a one-line Cantonese description
        self.assertIsInstance(ap.header, settings_gui._PageHeader)
        self.assertEqual(ap.header.title_label.text(), "外觀")
        self.assertTrue(ap.header.description_label.text().strip())
        self.assertIn("控制中心", ap.header.description_label.text())
        self.assertIsInstance(ap.theme_tile, settings_gui._ChoiceTile)
        self.assertIsInstance(ap.accent_tile, settings_gui._SettingTile)
        self.assertIsInstance(ap.autostart_tile, settings_gui._SettingTile)

        # three _Tile captions with a non-empty helper each
        self.assertEqual([t.caption_text() for t in ap.tiles], self.CAPTIONS)
        for tile in ap.tiles:
            self.assertIsInstance(tile, settings_gui._Tile)
            self.assertTrue(tile.helper_text().strip(), tile.caption_text())
            margins = tile.body.contentsMargins()
            self.assertEqual((margins.left(), margins.top(),
                              margins.right(), margins.bottom()),
                             (22, 18, 22, 18))

        # 2-column grid: 主題 | 強調色 on the first row, 開機自啟動 below
        grid = ap.tile_grid.grid
        self.assertEqual(grid.horizontalSpacing(), 14)
        self.assertEqual(grid.verticalSpacing(), 14)
        self.assertEqual(grid.columnStretch(0), grid.columnStretch(1))
        positions = []
        for tile in ap.tiles:
            idx = grid.indexOf(tile)
            self.assertGreaterEqual(idx, 0)
            positions.append(grid.getItemPosition(idx)[:2])
        self.assertEqual(positions, [(0, 0), (0, 1), (1, 0)])
        # visible in the shown tab, labels readable and token-styled
        self.assertTrue(all(t.isVisible() for t in ap.tiles))
        allowed = {"TileCaption", "TileValue", "TileValueCompact",
                   "TileHelper", "TileHelperSuccess"}
        for tile in ap.tiles:
            for label in tile.findChildren(QtWidgets.QLabel):
                if not label.objectName():
                    # qfluentwidgets' own SwitchButton label
                    self.assertIsInstance(label.parent(),
                                          settings_gui.SwitchButton)
                    continue
                self.assertIn(label.objectName(), allowed)
                self.assertIn("QLabel#%s" % label.objectName(),
                              win.styleSheet())

    def test_theme_tile_displays_friendly_cantonese_but_keeps_raw_values(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        ap = win.appearance_page
        theme = ap.theme
        self.assertEqual([theme.itemText(i) for i in range(theme.count())],
                         ["跟隨系統", "淺色", "深色"])
        self.assertEqual([theme.itemData(i) for i in range(theme.count())],
                         ["system", "light", "dark"])
        self.assertEqual(theme.currentText(), "system")  # raw stored value
        self.assertEqual(theme.displayText(), "跟隨系統")
        self.assertEqual(ap.theme_tile.value_text(), "跟隨系統")
        self.assertEqual(ap.theme_tile.action_button.text(), "更改 →")
        self.assertEqual(
            [a.text().strip() for a in ap.theme_tile._menu.actions()],
            ["✓ 跟隨系統", "淺色", "深色"])
        # choosing from the menu is the visible path and keeps raw data
        ap.theme_tile._menu.actions()[2].trigger()
        self.assertEqual(theme.currentText(), "dark")
        self.assertEqual(ap.theme_tile.value_text(), "深色")
        self.assertTrue(win.is_dirty())
        ap.theme_tile._menu.actions()[1].trigger()
        self.assertEqual(theme.currentText(), "light")
        self.assertEqual(ap.theme_tile.value_text(), "淺色")
        theme.setCurrentText("dark")
        self.assertEqual(ap.theme_tile.value_text(), "深色")
        self.assertTrue(
            ap.theme_tile._menu.actions()[2].text().startswith("✓"))

    # ---- live theme / accent ----------------------------------------------

    def test_theme_change_applies_live_without_save_or_losing_dirty_state(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.show()
        win.select_tab("appearance")
        _pump()
        ap = win.appearance_page
        self.assertFalse(win.is_dirty())
        self.assertFalse(win.save_button.isEnabled())

        ap.theme.setCurrentText("dark")
        _pump()
        self.assertEqual(win._tokens["canvas"], "#0B1220")
        self.assertEqual(win._tokens["surface"], "#141D2E")
        self.assertIn("#0B1220", win.styleSheet())
        self.assertIn("#141D2E", win.styleSheet())
        self.assertTrue(settings_gui.isDarkTheme())
        # live preview is an unsaved edit: the baseline and stored cfg stay put
        self.assertTrue(win.is_dirty())
        self.assertTrue(win.save_button.isEnabled())
        self.assertEqual(win._saved_state["theme"], "system")
        self.assertEqual(win.cfg["ui"]["theme"], "system")
        self.assertEqual(win.dirty_label.text(), "有未儲存嘅改動")
        # the custom-painted bits re-took their tokens too
        self.assertEqual(ap.autostart.darkTextColor.name().upper(),
                         win._tokens["caption"])
        self.assertIs(ap.accent_button._tokens, win._tokens)

        # switching tabs keeps the live theme and the dirty state
        win.select_tab("dictation")
        _pump()
        self.assertEqual(win._tokens["canvas"], "#0B1220")
        self.assertIn("#0B1220", win.styleSheet())
        self.assertIn("#141D2E", win.styleSheet())
        self.assertTrue(settings_gui.isDarkTheme())
        win.select_tab("appearance")
        self.assertEqual(ap.theme.currentText(), "dark")
        self.assertEqual(ap.theme_tile.value_text(), "深色")
        self.assertTrue(win.is_dirty())

        ap.theme.setCurrentText("light")
        _pump()
        self.assertEqual(win._tokens["canvas"], "#F3F4F7")
        self.assertEqual(win._tokens["surface"], "#FFFFFF")
        self.assertIn("#F3F4F7", win.styleSheet())
        self.assertIn("#FFFFFF", win.styleSheet())
        self.assertNotIn("#0B1220", win.styleSheet())
        self.assertFalse(settings_gui.isDarkTheme())
        self.assertEqual(ap.autostart.darkTextColor.name().upper(),
                         win._tokens["caption"])
        # still dirty against the saved 'system' theme, still not persisted
        self.assertTrue(win.is_dirty())
        self.assertEqual(win._saved_state["theme"], "system")
        self.assertEqual(win.cfg["ui"]["theme"], "system")
        self.assertFalse(os.path.exists(self._path()))

    def test_other_unsaved_edits_survive_a_live_theme_change(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.show()
        win.select_tab("dictation")
        win.language_page.output.setCurrentIndex(1)  # 逐字打字
        win.select_tab("appearance")
        win.appearance_page.theme.setCurrentText("light")
        for key in ("recording", "model", "dictation", "appearance"):
            win.select_tab(key)
            _pump()
            self.assertEqual(win.language_page.output.currentData(), "type")
            self.assertEqual(win.appearance_page.theme.currentText(), "light")
            self.assertEqual(win._tokens["canvas"], "#F3F4F7")
            self.assertTrue(win.save_button.isEnabled())
        self._save_quietly(win)
        cfg = self._saved_cfg()
        self.assertEqual(cfg["delivery_mode"], "type")
        self.assertEqual(cfg["ui"]["theme"], "light")
        self.assertFalse(win.is_dirty())

    def test_accent_change_and_reset_apply_live(self):
        from PySide6 import QtGui
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.show()
        win.select_tab("appearance")
        _pump()
        ap = win.appearance_page
        self.assertEqual(ap.accent_tile.value_text(), "#22D2FF")
        self.assertEqual(win._tokens["accent"], "#22D2FF")

        ap.accent_button.setColor(QtGui.QColor("#FF8800"))
        _pump()
        self.assertEqual(win._tokens["accent"], "#FF8800")
        self.assertIn("#FF8800", win.styleSheet())
        self.assertEqual(ap.accent_tile.value_text(), "#FF8800")
        self.assertEqual(ap.accent_button.color.name().upper(), "#FF8800")
        self.assertTrue(win.is_dirty())
        self.assertEqual(win._saved_state["accent"], "#22D2FF")
        self.assertEqual(win.cfg["ui"]["accent"], "#22D2FF")
        self.assertFalse(os.path.exists(self._path()))

        # save the orange accent, then make a different edit and reset it
        self._save_quietly(win)
        self.assertEqual(self._saved_cfg()["ui"]["accent"], "#FF8800")
        self.assertFalse(win.is_dirty())
        ap.accent_button.setColor(QtGui.QColor("#112233"))
        self.assertTrue(win.is_dirty())
        self.assertEqual(ap.reset_accent_button.text(), "重設 →")
        ap.reset_accent_button.click()
        _pump()
        self.assertEqual(ap.accent_button.color.name().upper(), "#22D2FF")
        self.assertEqual(win._tokens["accent"], "#22D2FF")
        self.assertIn("#22D2FF", win.styleSheet())
        self.assertEqual(ap.accent_tile.value_text(), "#22D2FF")
        # reset went back to the brand default, which is not what was saved
        self.assertTrue(win.is_dirty())
        self.assertTrue(win.save_button.isEnabled())
        # reset again is a no-op and never adds a change of its own
        ap.reset_accent_button.click()
        self.assertEqual(win._saved_state["accent"], "#FF8800")

    def test_revert_restores_saved_theme_and_accent_live(self):
        from PySide6 import QtGui
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.show()
        win.select_tab("appearance")
        _pump()
        ap = win.appearance_page
        # saved baseline: light + brand accent
        ap.theme.setCurrentText("light")
        self._save_quietly(win)
        self.assertFalse(win.is_dirty())
        self.assertEqual(win._tokens["canvas"], "#F3F4F7")
        self.assertFalse(settings_gui.isDarkTheme())

        # live preview: dark + orange, both unsaved
        ap.theme.setCurrentText("dark")
        ap.accent_button.setColor(QtGui.QColor("#FF8800"))
        _pump()
        self.assertEqual(win._tokens["canvas"], "#0B1220")
        self.assertEqual(win._tokens["accent"], "#FF8800")
        self.assertTrue(settings_gui.isDarkTheme())
        self.assertTrue(win.is_dirty())

        win.revert_button.click()
        _pump()
        self.assertEqual(ap.theme.currentText(), "light")
        self.assertEqual(ap.theme_tile.value_text(), "淺色")
        self.assertEqual(ap.accent_button.color.name().upper(), "#22D2FF")
        self.assertEqual(ap.accent_tile.value_text(), "#22D2FF")
        # the shell + qfluentwidgets went back to the saved theme/accent live
        self.assertEqual(win._tokens["canvas"], "#F3F4F7")
        self.assertEqual(win._tokens["accent"], "#22D2FF")
        self.assertIn("#F3F4F7", win.styleSheet())
        self.assertNotIn("#0B1220", win.styleSheet())
        self.assertFalse(settings_gui.isDarkTheme())
        self.assertEqual(ap.autostart.darkTextColor.name().upper(),
                         win._tokens["caption"])
        self.assertFalse(win.is_dirty())
        self.assertFalse(win.save_button.isEnabled())
        self.assertEqual(win.dirty_label.text(), "所有改動已儲存")
        self.assertEqual(self._saved_cfg()["ui"],
                         {"theme": "light", "accent": "#22D2FF"})

    def test_save_persists_raw_theme_accent_and_reopen_applies_them(self):
        from PySide6 import QtGui
        win = self._win()
        self.addCleanup(win.deleteLater)
        win.select_tab("appearance")
        ap = win.appearance_page
        ap.theme.setCurrentText("dark")
        ap.accent_button.setColor(QtGui.QColor("#FF8800"))
        self.assertTrue(win.is_dirty())
        self._save_quietly(win)
        self.assertFalse(win.is_dirty())
        self.assertEqual(self._saved_cfg()["ui"],
                         {"theme": "dark", "accent": "#FF8800"})
        self.assertEqual(win._tokens["canvas"], "#0B1220")
        self.assertEqual(win._tokens["accent"], "#FF8800")

        reopened = self._win()
        self.addCleanup(reopened.deleteLater)
        rap = reopened.appearance_page
        self.assertEqual(rap.theme.currentText(), "dark")  # raw value
        self.assertEqual(rap.theme_tile.value_text(), "深色")
        self.assertEqual(rap.accent_button.color.name().upper(), "#FF8800")
        self.assertEqual(rap.accent_tile.value_text(), "#FF8800")
        self.assertEqual(reopened._tokens["canvas"], "#0B1220")
        self.assertEqual(reopened._tokens["accent"], "#FF8800")
        self.assertIn("#0B1220", reopened.styleSheet())
        self.assertIn("#FF8800", reopened.styleSheet())
        self.assertTrue(settings_gui.isDarkTheme())
        self.assertFalse(reopened.is_dirty())
        self.assertFalse(reopened.save_button.isEnabled())

        # a persisted light theme also comes back on reopen
        rap.theme.setCurrentText("light")
        self.assertEqual(reopened._tokens["canvas"], "#F3F4F7")
        self.assertFalse(settings_gui.isDarkTheme())
        self._save_quietly(reopened)
        again = self._win()
        self.addCleanup(again.deleteLater)
        self.assertEqual(again.appearance_page.theme.currentText(), "light")
        self.assertEqual(again._tokens["canvas"], "#F3F4F7")
        self.assertEqual(again._tokens["accent"], "#FF8800")
        self.assertFalse(settings_gui.isDarkTheme())
        self.assertFalse(again.is_dirty())

    def test_system_theme_choice_follows_the_os_theme(self):
        import qfluentwidgets.common.config as qconfig_mod
        win = self._win()
        self.addCleanup(win.deleteLater)
        ap = win.appearance_page
        self.assertEqual(settings_gui._fluent_theme("system"),
                         settings_gui.Theme.AUTO)
        self.assertEqual(settings_gui._fluent_theme("light"),
                         settings_gui.Theme.LIGHT)
        self.assertEqual(settings_gui._fluent_theme("dark"),
                         settings_gui.Theme.DARK)
        ap.theme.setCurrentText("dark")
        self.assertTrue(settings_gui.isDarkTheme())
        with mock.patch.object(qconfig_mod.darkdetect, "theme",
                               return_value="Light"):
            ap.theme.setCurrentText("system")
            self.assertEqual(ap.theme.currentText(), "system")
            self.assertEqual(ap.theme_tile.value_text(), "跟隨系統")
            self.assertFalse(settings_gui.isDarkTheme())
            self.assertEqual(win._tokens["canvas"], "#F3F4F7")
            self.assertIn("#F3F4F7", win.styleSheet())
            ap.theme.setCurrentText("light")
        with mock.patch.object(qconfig_mod.darkdetect, "theme",
                               return_value="Dark"):
            ap.theme.setCurrentText("system")
            self.assertTrue(settings_gui.isDarkTheme())
            self.assertEqual(win._tokens["canvas"], "#0B1220")
            self.assertIn("#0B1220", win.styleSheet())

    # ---- 開機自啟動 ---------------------------------------------------------

    def test_autostart_tile_reflects_applied_state_and_is_the_save_seam(self):
        ap_mod = settings_gui
        # applied state (registry/task) says ON, even if cfg intent says off
        with mock.patch.object(ap_mod, "_autostart_applied", return_value=True):
            win = self._win("on/settings.json")
        self.addCleanup(win.deleteLater)
        ap = win.appearance_page
        self.assertTrue(ap.autostart.isChecked())
        self.assertEqual(ap.autostart_tile.value_text(), "開")
        self.assertEqual(ap.autostart.getOnText(), "開")
        self.assertEqual(ap.autostart.getOffText(), "關")
        self.assertEqual(ap.autostart.accessibleName(), "開機自啟動")
        self.assertIs(win.general_page.autostart, ap.autostart)
        self.assertFalse(win.is_dirty())

        # applied state says OFF on a fresh path
        with mock.patch.object(ap_mod, "_autostart_applied", return_value=False):
            other = self._win("off/settings.json")
        self.addCleanup(other.deleteLater)
        self.assertFalse(other.appearance_page.autostart.isChecked())
        self.assertEqual(other.appearance_page.autostart_tile.value_text(), "關")
        self.assertFalse(other.is_dirty())

        # save() still applies the switch through autostart.apply_intent
        ap.autostart.setChecked(False)
        self.assertEqual(ap.autostart_tile.value_text(), "關")
        self.assertTrue(win.is_dirty())
        with mock.patch.object(ap_mod.autostart, "apply_intent") as applied, \
                mock.patch.object(ap_mod.InfoBar, "success"):
            win.save()
        applied.assert_called_once_with(enabled=False, sync_task=True)
        self.assertEqual(
            self._saved_cfg("on/settings.json")["general"]["start_at_login"],
            False)
        self.assertFalse(win.is_dirty())
        self.assertIs(win.general_page.autostart, ap.autostart)




class RecordingTabTest(unittest.TestCase):
    """Ticket 03: the 錄音 tab is a Variant-B 錄音裝置 + 試咪 tile page."""

    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(_flush_deleted_windows)

    def _win(self):
        from settings_gui import SettingsWindow
        return SettingsWindow(os.path.join(self.tmp, "settings.json"))

    def _saved_cfg(self):
        with open(os.path.join(self.tmp, "settings.json"),
                  encoding="utf-8") as f:
            return json.load(f)

    def _save_quietly(self, win):
        with mock.patch.object(settings_gui.autostart, "apply_intent"), \
                mock.patch.object(settings_gui.InfoBar, "success"):
            return win.save()

    # ---- the two tiles / tile language ------------------------------------

    def test_recording_tab_has_device_and_mic_test_tiles(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        page = win.recording_page
        self.assertIsInstance(page.header, settings_gui._PageHeader)
        self.assertEqual(page.header.title_label.text(), "錄音")
        self.assertTrue(page.header.description_label.text().strip())
        self.assertEqual([t.caption_text() for t in page.tiles],
                         ["錄音裝置", "試咪"])
        self.assertTrue(all(isinstance(t, settings_gui._Tile)
                            for t in page.tiles))
        self.assertTrue(all(t.helper_text().strip() for t in page.tiles))
        # same 2-col equal-width tile grid as the 聽寫 dashboard
        grid = page.tile_grid.grid
        positions = []
        for tile in page.tiles:
            idx = grid.indexOf(tile)
            self.assertGreaterEqual(idx, 0)
            row, col, rowspan, colspan = grid.getItemPosition(idx)
            positions.append((row, col))
            self.assertEqual((rowspan, colspan), (1, 1))
        self.assertEqual(positions, [(0, 0), (0, 1)])
        self.assertEqual(grid.horizontalSpacing(), 14)
        self.assertEqual(grid.verticalSpacing(), 14)
        self.assertEqual(grid.columnStretch(0), grid.columnStretch(1))
        margins = page.tiles[0].body.contentsMargins()
        self.assertEqual((margins.left(), margins.top(),
                          margins.right(), margins.bottom()), (22, 18, 22, 18))
        self.assertIn("border-radius: 16px", win.styleSheet())
        win.select_tab("recording")
        self.assertIs(win.tab_stack.currentWidget(), win.tab_pages["recording"])
        self.assertTrue(page.isAncestorOf(page.device_tile))
        self.assertTrue(win.tab_pages["recording"].content.isAncestorOf(page))
        with mock.patch.object(win, "test_mic") as mocked:
            page.test_mic_button.click()
        mocked.assert_called_once_with()

    # ---- 錄音裝置 -----------------------------------------------------------

    def test_device_combo_lists_devices_with_friendly_default(self):
        devices = [{"index": 1, "name": "Mic One"},
                   {"index": 2, "name": "Mic Two"},
                   {"index": 3, "name": "Mic One"}]
        with mock.patch.object(settings_gui.audio_io, "list_input_devices",
                               return_value=devices):
            win = self._win()
        self.addCleanup(win.deleteLater)
        device = win.recording_page.device
        self.assertEqual(device.count(), 3)  # duplicate names collapsed
        self.assertEqual([device.itemText(i) for i in range(device.count())],
                         ["預設麥克風", "Mic One", "Mic Two"])
        self.assertEqual([device.itemData(i) for i in range(device.count())],
                         ["default", "Mic One", "Mic Two"])
        self.assertEqual(device.currentText(), "default")       # raw seam
        self.assertEqual(device.currentData(), "default")
        self.assertEqual(device.displayText(), "預設麥克風")    # visible text
        self.assertEqual(win.recording_page.device_tile.value_text(),
                         "預設麥克風")
        self.assertEqual(
            win.recording_page.device_tile.action_button.accessibleName(),
            "更改錄音裝置")

    def test_selecting_device_marks_footer_dirty_and_saves_raw_value(self):
        devices = [{"index": 1, "name": "Mic One"},
                   {"index": 2, "name": "Mic Two"}]
        with mock.patch.object(settings_gui.audio_io, "list_input_devices",
                               return_value=devices):
            win = self._win()
        self.addCleanup(win.deleteLater)
        device = win.recording_page.device
        self.assertFalse(win.save_button.isEnabled())
        device.setCurrentIndex(1)  # Mic One
        self.assertEqual(win.dirty_label.text(), "有未儲存嘅改動")
        self.assertTrue(win.save_button.isEnabled())
        self.assertEqual(win.recording_page.device_tile.value_text(), "Mic One")
        # switching tabs does not drop the unsaved choice
        win.select_tab("model")
        win.select_tab("recording")
        self.assertEqual(win.recording_page.device.currentText(), "Mic One")
        self.assertTrue(win.save_button.isEnabled())
        self._save_quietly(win)
        self.assertEqual(self._saved_cfg()["recording"]["device"], "Mic One")
        self.assertFalse(win.save_button.isEnabled())

        with mock.patch.object(settings_gui.audio_io, "list_input_devices",
                               return_value=devices):
            reopened = self._win()
        self.addCleanup(reopened.deleteLater)
        self.assertEqual(reopened.recording_page.device.currentText(), "Mic One")
        self.assertEqual(reopened.recording_page.device.displayText(), "Mic One")
        self.assertEqual(reopened.recording_page.device_tile.value_text(),
                         "Mic One")
        self.assertFalse(reopened.save_button.isEnabled())

        # Selecting the friendly label must save the raw "default" string.
        reopened.recording_page.device.setCurrentText("預設麥克風")
        self.assertEqual(reopened.recording_page.device.currentText(), "default")
        self.assertTrue(reopened.save_button.isEnabled())
        self._save_quietly(reopened)
        self.assertEqual(self._saved_cfg()["recording"]["device"], "default")

    def test_revert_restores_the_device_choice(self):
        devices = [{"index": 1, "name": "Mic One"}]
        with mock.patch.object(settings_gui.audio_io, "list_input_devices",
                               return_value=devices):
            win = self._win()
        self.addCleanup(win.deleteLater)
        win.recording_page.device.setCurrentIndex(1)
        self.assertTrue(win.is_dirty())
        win.revert_button.click()
        self.assertEqual(win.recording_page.device.currentIndex(), 0)
        self.assertEqual(win.recording_page.device.currentText(), "default")
        self.assertFalse(win.is_dirty())

    # ---- 試咪: status / button / palette tokens ----------------------------

    def test_test_state_updates_button_and_status_with_palette_tokens(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        page = win.recording_page
        tokens = win._tokens
        expected = {
            "recording": ("錄緊…", False, "danger", "錄緊"),
            "playing": ("播緊…", False, "accent_text", "播緊"),
            "done": ("試咪", True, "success", "完成"),
            "idle": ("試咪", True, "caption", "閒置"),
        }
        for state, (button, enabled, token, word) in expected.items():
            page._test_state(state)
            self.assertEqual(page.test_mic_button.text(), button, state)
            self.assertEqual(page.test_mic_button.isEnabled(), enabled, state)
            self.assertIn(word, page.test_status.text(), state)
            self.assertEqual(page.test_status.property("tone"), state)
            self.assertEqual(page.test_status.styleSheet(), "", state)
            if state == "recording":
                self.assertIn("預設麥克風", page.test_status.text())
            if state == "idle":
                self.assertIn(
                    "QLabel#MicTestStatus { color: %s;" % tokens[token],
                    win.styleSheet())
            else:
                self.assertIn(
                    'QLabel#MicTestStatus[tone="%s"] { color: %s; }'
                    % (state, tokens[token]),
                    win.styleSheet())
        for old_hex in ("#d43333", "#0078d4", "#16a34a", "#7a7a7a"):
            self.assertNotIn(old_hex, win.styleSheet().lower())
            self.assertNotIn(old_hex, page.test_status.styleSheet().lower())

    def test_meter_is_an_accent_progress_bar_with_palette_tokens(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        meter = win.recording_page.meter
        self.assertIsInstance(meter, QtWidgets.QProgressBar)
        self.assertEqual((meter.minimum(), meter.maximum()), (0, 100))
        self.assertFalse(meter.isTextVisible())
        self.assertIn("QProgressBar#MicMeter", win.styleSheet())
        for dark in (True, False):
            tokens = settings_gui._palette(dark, "#22D2FF")
            qss = settings_gui._tile_stylesheet(tokens)
            self.assertIn("QProgressBar#MicMeter", qss)
            self.assertIn(tokens["accent_text"], qss)
        self.assertEqual(meter.accessibleName(), "試咪音量")

    # ---- win.test_mic() still wires _MicTest to the page meter ------------

    def test_test_mic_wires_mic_test_to_page_meter_and_emits_state(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        page = win.recording_page

        class FakeMicTest(object):
            made = []

            def __init__(self, device, meter=None, parent=None):
                self.device = device
                self.meter = meter
                self.parent = parent
                self.signals = settings_gui._MicSignals()
                if meter is not None:
                    self.signals.meter.connect(meter.setValue)
                self.started = False
                FakeMicTest.made.append(self)

            def start(self):
                self.started = True

        with mock.patch.object(settings_gui, "_MicTest", FakeMicTest):
            win.test_mic()
        self.assertEqual(len(FakeMicTest.made), 1)
        fake = FakeMicTest.made[0]
        self.assertEqual(fake.device, "default")  # the raw device string
        self.assertIs(fake.meter, page.meter)
        self.assertIs(fake.parent, win)
        self.assertTrue(fake.started)
        self.assertIs(win._mic_process, fake)
        self.assertEqual(page.test_mic_button.text(), "錄緊…")
        self.assertFalse(page.test_mic_button.isEnabled())
        self.assertEqual(page.test_status.property("tone"), "recording")

        fake.signals.meter.emit(55.0)
        self.assertEqual(page.meter.value(), 55)
        fake.signals.state.emit("playing")
        self.assertEqual(page.test_mic_button.text(), "播緊…")
        self.assertEqual(page.test_status.property("tone"), "playing")
        fake.signals.state.emit("done")
        self.assertEqual(page.test_mic_button.text(), "試咪")
        self.assertTrue(page.test_mic_button.isEnabled())
        self.assertEqual(page.test_status.property("tone"), "done")

        # error → InfoBar + back to idle
        with mock.patch.object(settings_gui.InfoBar, "error") as err:
            with mock.patch.object(settings_gui, "_MicTest", FakeMicTest):
                win.test_mic()
            FakeMicTest.made[-1].signals.error.emit("no device")
        self.assertEqual(page.test_mic_button.text(), "試咪")
        self.assertTrue(page.test_mic_button.isEnabled())
        self.assertEqual(page.test_status.property("tone"), "idle")
        err.assert_called_once()
        self.assertEqual(err.call_args[0][0], "試咪失敗")


class SettingsReopenTest(unittest.TestCase):
    """Settings must reopen after close (regression for the QApplication
    singleton bug: a fresh QApplication per open threw on the second open).

    Runs in a subprocess with a clean QApplication lifecycle: the module-level
    QApplication above would otherwise occupy the singleton and mask the bug.
    Drives the real user-facing seam (whispertrad.open_settings_gui -> close
    -> reopen) and asserts each open shows a window and each close clears the
    already-open guard. settings_gui must NOT be imported on the main thread
    first: qfluentwidgets' module-level QObjects must be created on the same
    thread as the QApplication, so the fixture reads window state via the
    cached module only after the GUI thread has booted it.
    """

    _FIXTURE = r'''
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, {repo!r})

import paths

paths.settings_file = lambda: os.path.join(
    tempfile.mkdtemp(), "settings.json")

import whispertrad


def wait(cond, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cond():
            return True
        time.sleep(0.05)
    return False


def open_close(n):
    whispertrad.open_settings_gui()
    # settings_gui is imported lazily on the GUI thread; importing it here is a
    # cache hit (no re-init), only to read window state.
    import settings_gui
    if not wait(lambda: bool(settings_gui._open_windows)):
        print("open #%d: no window" % n, flush=True)
        return False
    win = settings_gui._open_windows[0]
    from PySide6 import QtCore
    QtCore.QMetaObject.invokeMethod(win, "close",
                                    QtCore.Qt.QueuedConnection)
    if not wait(lambda: whispertrad._settings_win is None):
        print("open #%d: guard not cleared" % n, flush=True)
        return False
    print("open #%d: ok" % n, flush=True)
    return True


ok = True
for i in range(1, 4):
    ok = open_close(i) and ok
print("RESULT:", "PASS" if ok else "FAIL", flush=True)
sys.exit(0 if ok else 1)
'''

    def test_settings_window_reopens_after_close(self):
        import subprocess
        repo = os.path.dirname(os.path.abspath(__file__))
        fd, script = tempfile.mkstemp(suffix=".py")
        os.close(fd)
        with open(script, "w") as f:
            f.write(self._FIXTURE.format(repo=repo))
        try:
            env = dict(os.environ)
            env["QT_QPA_PLATFORM"] = "offscreen"
            proc = subprocess.run(
                [sys.executable, script], env=env, capture_output=True,
                text=True, timeout=120)
        finally:
            os.unlink(script)
        self.assertEqual(
            proc.returncode, 0,
            "reopen fixture failed:\nstdout:\n%s\nstderr:\n%s"
            % (proc.stdout, proc.stderr))
        self.assertIn("RESULT: PASS", proc.stdout)


class LogViewerTest(unittest.TestCase):
    """Ticket 03 seams: LogTailer (pure tail logic) + _drain_reqs tag dispatch."""

    def tearDown(self):
        _teardown_app()

    def test_tailer_reads_full_file_from_scratch(self):
        tmp = tempfile.mkdtemp()
        log_path = os.path.join(tmp, "app.log")
        with open(log_path, "w", encoding="utf-8") as f:
            f.write("first\nsecond\n")
        t = settings_gui.LogTailer(log_path)
        self.assertEqual(t.read_new(), "first\nsecond\n")
        self.assertEqual(t.read_new(), "")

    def test_tailer_returns_only_appended_lines(self):
        tmp = tempfile.mkdtemp()
        log_path = os.path.join(tmp, "app.log")
        with open(log_path, "w", encoding="utf-8") as f:
            f.write("first\n")
        t = settings_gui.LogTailer(log_path)
        self.assertEqual(t.read_new(), "first\n")
        with open(log_path, "a", encoding="utf-8") as f:
            f.write("second\n")
        self.assertEqual(t.read_new(), "second\n")
        self.assertEqual(t.read_new(), "")

    def test_tailer_survives_missing_file(self):
        tmp = tempfile.mkdtemp()
        log_path = os.path.join(tmp, "missing.log")
        t = settings_gui.LogTailer(log_path)
        self.assertEqual(t.read_new(), "")

    def test_tailer_survives_truncated_file(self):
        tmp = tempfile.mkdtemp()
        log_path = os.path.join(tmp, "app.log")
        with open(log_path, "w", encoding="utf-8") as f:
            f.write("longer first line\n")
        t = settings_gui.LogTailer(log_path)
        self.assertEqual(t.read_new(), "longer first line\n")
        # simulate the log being rewritten shorter
        with open(log_path, "w", encoding="utf-8") as f:
            f.write("short\n")
        self.assertEqual(t.read_new(), "short\n")

    def test_drain_reqs_log_tag_opens_viewer(self):
        tmp = tempfile.mkdtemp()
        log_path = os.path.join(tmp, "app.log")
        with open(log_path, "w", encoding="utf-8") as f:
            f.write("history line\n")
        q = queue.Queue()
        q.put(("log", log_path, None))
        settings_gui._drain_reqs(q)
        self.assertEqual(len(settings_gui._open_windows), 1)
        win = settings_gui._open_windows[0]
        self.assertIsInstance(win, settings_gui.LogViewerWindow)
        self.assertIn("history line", win.text.toPlainText())
        win.close()
        _pump()

    def test_drain_reqs_settings_tag_still_opens_settings(self):
        tmp = tempfile.mkdtemp()
        cfg_path = os.path.join(tmp, "settings.json")
        with open(cfg_path, "w", encoding="utf-8") as f:
            f.write("{}")
        q = queue.Queue()
        closed = []
        q.put(("settings", cfg_path, lambda: closed.append(True)))
        settings_gui._drain_reqs(q)
        self.assertEqual(len(settings_gui._open_windows), 1)
        win = settings_gui._open_windows[0]
        self.assertIsInstance(win, settings_gui.SettingsWindow)
        win.close()
        _pump()
        self.assertEqual(closed, [True])


class OnboardingRequestDispatchTest(unittest.TestCase):
    """Ticket 03: _drain_reqs dispatches the onboarding tag while keeping the
    legacy settings/log tags working."""

    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        self._saved_windows = list(settings_gui._open_windows)
        settings_gui._open_windows[:] = []
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        for win in list(settings_gui._open_windows):
            try:
                win.close()
                win.deleteLater()
            except Exception:
                pass
        settings_gui._open_windows[:] = self._saved_windows
        _flush_deleted_windows()

    def _write_cfg(self):
        cfg_path = os.path.join(self.tmp, "settings.json")
        with open(cfg_path, "w", encoding="utf-8") as f:
            f.write("{}")
        return cfg_path

    def test_drain_reqs_onboarding_tag_opens_wizard_with_callback(self):
        cfg_path = self._write_cfg()
        q = queue.Queue()
        cb = lambda: None  # noqa: E731
        q.put(("onboarding", (cfg_path, cb), None))
        with mock.patch.object(settings_gui.OnboardingWizard, "show") as show:
            settings_gui._drain_reqs(q)
        self.assertEqual(len(settings_gui._open_windows), 1)
        win = settings_gui._open_windows[0]
        self.assertIsInstance(win, settings_gui.OnboardingWizard)
        self.assertEqual(win.cfg_path, cfg_path)
        self.assertIs(win._on_model_installed, cb)
        self.assertTrue(show.called)

    def test_drain_reqs_onboarding_accepts_bare_cfg_path_string(self):
        cfg_path = self._write_cfg()
        q = queue.Queue()
        q.put(("onboarding", cfg_path, None))
        with mock.patch.object(settings_gui.OnboardingWizard, "show"):
            settings_gui._drain_reqs(q)
        self.assertEqual(len(settings_gui._open_windows), 1)
        win = settings_gui._open_windows[0]
        self.assertIsInstance(win, settings_gui.OnboardingWizard)
        self.assertEqual(win.cfg_path, cfg_path)
        self.assertIsNone(win._on_model_installed)

    def test_drain_reqs_legacy_settings_and_log_tags_still_dispatch(self):
        cfg_path = self._write_cfg()
        log_path = os.path.join(self.tmp, "app.log")
        with open(log_path, "w", encoding="utf-8") as f:
            f.write("line\n")
        q = queue.Queue()
        q.put(("settings", cfg_path, None))
        q.put(("log", log_path, None))
        q.put(("onboarding", (cfg_path, None), None))
        with mock.patch.object(settings_gui.SettingsWindow, "show"), \
                mock.patch.object(settings_gui.LogViewerWindow, "show"), \
                mock.patch.object(settings_gui.OnboardingWizard, "show"):
            settings_gui._drain_reqs(q)
        windows = list(settings_gui._open_windows)
        self.assertEqual(len(windows), 3)
        self.assertIsInstance(windows[0], settings_gui.SettingsWindow)
        self.assertIsInstance(windows[1], settings_gui.LogViewerWindow)
        self.assertIsInstance(windows[2], settings_gui.OnboardingWizard)


class AccessibilityTabOrderTest(unittest.TestCase):
    """Ticket 06: every setting control has an accessible name, and the Tab
    chain runs top bar → the active tab's tiles → the shared footer."""

    TABS = ("dictation", "recording", "model", "appearance")

    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(_flush_deleted_windows)

    def _win(self):
        from settings_gui import SettingsWindow
        win = SettingsWindow(os.path.join(self.tmp, "settings.json"))
        self.addCleanup(win.deleteLater)
        win.show()
        _pump()
        return win

    @staticmethod
    def _focus_chain(start):
        """Every widget with a focus policy, in nextInFocusChain order, once."""
        chain = [start]
        cur = start
        for _ in range(2000):
            cur = cur.nextInFocusChain()
            if cur is start:
                return chain
            if cur is not None and cur.focusPolicy() != QtCore.Qt.NoFocus:
                chain.append(cur)
        raise AssertionError("focus chain did not close")

    def test_main_setting_controls_on_every_tab_have_an_accessible_name(self):
        win = self._win()
        d = win.dictation_page
        r = win.recording_page
        m = win.model_page
        ms = win.models_page
        ap = win.appearance_page
        expected = [
            ("tab 聽寫", win.tabs["dictation"], "聽寫"),
            ("tab 錄音", win.tabs["recording"], "錄音"),
            ("tab 模型", win.tabs["model"], "模型"),
            ("tab 外觀", win.tabs["appearance"], "外觀"),
            ("hotkey capture", d.hotkey, "聽寫熱鍵"),
            ("hotkey action", d.hotkey_tile.action_button, "更改聽寫熱鍵"),
            ("dictation mic action", d.mic_action, "試咪"),
            ("language action", d.language_tile.action_button, "更改語言"),
            ("traditional switch", d.trad_switch, "簡體 → 香港繁體"),
            ("output action", d.output_tile.action_button, "更改輸出方式"),
            ("model tile action", d.model_tile.action_button, "去模型分頁"),
            ("recording device action", r.device_tile.action_button,
             "更改錄音裝置"),
            ("mic test button", r.test_mic_button, "試咪"),
            ("mic meter", r.meter, "試咪音量"),
            ("mic test status", r.test_status, "試咪狀態"),
            ("model combo", m.model, "聽寫模型"),
            ("compute combo", m.compute, "運算裝置"),
            ("model search", ms.search, "搜尋模型"),
            ("custom repo input", ms.repo_input, "自訂 repo 安裝"),
            ("custom repo button", ms.repo_button, "安裝自訂 repo"),
            ("theme action", ap.theme_tile.action_button, "更改主題"),
            ("accent picker", ap.accent_button, "強調色"),
            ("reset accent", ap.reset_accent_button, "重設強調色"),
            ("autostart switch", ap.autostart, "開機自啟動"),
            ("footer revert", win.revert_button, "還原變更"),
            ("footer save", win.save_button, "儲存變更"),
        ]
        for label, control, name in expected:
            self.assertEqual(control.accessibleName(), name, label)
        # model row actions carry the model name (not just "安裝"/"刪除")
        for row in ms.rows.values():
            self.assertIn("安裝", row["install_btn"].accessibleName())
            self.assertIn("刪除", row["delete_btn"].accessibleName())
            self.assertIn(row["name"], row["install_btn"].accessibleName())
            self.assertIn(row["name"], row["delete_btn"].accessibleName())
        # no focusable control anywhere in the window is left unnamed
        for widget in self._focus_chain(win.tabs["dictation"]):
            self.assertTrue(widget.accessibleName().strip(),
                            "%s %s" % (type(widget).__name__, widget.objectName()))

    def test_tab_order_runs_top_bar_then_tiles_then_footer(self):
        win = self._win()
        tabs = [win.tabs[key] for key in self.TABS]
        chain = self._focus_chain(win.tabs["dictation"])
        self.assertEqual(chain[:4], tabs)
        self.assertEqual(chain[-2:], [win.revert_button, win.save_button])
        pages = list(win.tab_pages.values())
        for widget in chain[4:-2]:
            self.assertTrue(any(p.isAncestorOf(widget) for p in pages), widget)
        # while a tab is active, its visible focus stops are exactly tabs →
        # that tab's controls → footer (hidden pages are skipped by Qt)
        for key in self.TABS:
            win.select_tab(key)
            _pump()
            visible = [w for w in chain if w.isVisibleTo(win)]
            self.assertEqual(visible[:4], tabs, key)
            self.assertEqual(visible[-2:], [win.revert_button, win.save_button],
                             key)
            for widget in visible[4:-2]:
                self.assertTrue(win.tab_pages[key].isAncestorOf(widget), key)
        win.select_tab("dictation")
        _pump()
        d = win.dictation_page
        self.assertEqual(
            [w for w in self._focus_chain(win.tabs["dictation"])
             if w.isVisibleTo(win)],
            tabs + [d.hotkey, d.hotkey_tile.action_button, d.mic_action,
                    d.language_tile.action_button, d.trad_switch,
                    d.output_tile.action_button, d.model_tile.action_button,
                    win.revert_button, win.save_button])

    def test_switch_is_a_keyboard_stop_and_toggles_with_space(self):
        from PySide6 import QtGui
        win = self._win()
        switch = win.dictation_page.trad_switch
        self.assertEqual(switch.focusPolicy(), QtCore.Qt.StrongFocus)
        self.assertEqual(switch.indicator.focusPolicy(), QtCore.Qt.NoFocus)
        switch.setFocus(QtCore.Qt.FocusReason.TabFocusReason)
        _pump()
        self.assertTrue(switch.hasFocus())
        before = switch.isChecked()
        event = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress,
                                QtCore.Qt.Key.Key_Space,
                                QtCore.Qt.KeyboardModifier.NoModifier, " ")
        QtWidgets.QApplication.sendEvent(switch, event)
        _pump()
        self.assertNotEqual(switch.isChecked(), before)
        self.assertTrue(win.is_dirty())


class GpuAnalysisTabTest(unittest.TestCase):
    """GPU 分析 + 模型建議: the 「GPU 與建議」 tile and the rows' fit badges."""

    SNAP = {
        "ok": True,
        "name": "NVIDIA GeForce RTX 3080",
        "total_mib": 10240,
        "free_mib": 5500,
        "cuda_usable": True,
        "cuda_reason": "",
        "compute_types": ["bfloat16", "float16", "float32", "int8",
                          "int8_bfloat16", "int8_float16", "int8_float32"],
        "error": "",
    }

    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(_flush_deleted_windows)

    def _win(self):
        from settings_gui import SettingsWindow
        return SettingsWindow(os.path.join(self.tmp, "settings.json"))

    def _saved_cfg(self):
        with open(os.path.join(self.tmp, "settings.json"), encoding="utf-8") as f:
            return json.load(f)

    def _save_quietly(self, win):
        with mock.patch.object(settings_gui.autostart, "apply_intent"), \
                mock.patch.object(settings_gui.InfoBar, "success"):
            return win.save()

    def test_gpu_tile_shows_snapshot_and_recommendation(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        tile = win.model_page.gpu_tile
        self.assertEqual(tile.caption_label.text(), "GPU 與建議")
        tile.apply_snapshot(self.SNAP)
        self.assertEqual(tile.gpu_label.text(), "NVIDIA GeForce RTX 3080")
        self.assertEqual(tile.vram_label.text(), "10.0 GB 總 · 5.4 GB 可用")
        self.assertEqual(tile.cuda_label.text(), "CUDA 可用")
        self.assertEqual(tile.rec_label.text(),
                         "建議：Whisper large-v2 (Cantonese)")
        self.assertEqual(
            tile.detail_label.text(),
            "最低 2.4 GB · 建議 3.4 GB（估算）· 夠 · 以 int8_float16 計 · 以廣東話推薦表計")
        self.assertEqual(tile.apply_btn.text(), "用呢個 →")
        self.assertFalse(tile.apply_btn.isHidden())
        self.assertEqual(tile._recommendation["model_id"],
                         "whisper-large-v2-cantonese")

    def test_use_this_selects_the_model_and_footer_saves(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        tile = win.model_page.gpu_tile
        tile.apply_snapshot(self.SNAP)
        tile.apply_btn.click()
        self.assertEqual(win.model_page.model.currentData(),
                         "whisper-large-v2-cantonese")
        self.assertTrue(win.is_dirty())
        # not persisted yet: the footer 儲存變更 is the only commit point
        self.assertEqual(win.cfg["model"]["preset"], "sensevoice")
        self._save_quietly(win)
        self.assertEqual(self._saved_cfg()["model"]["preset"],
                         "whisper-large-v2-cantonese")

    def test_english_uses_the_english_shortlist_and_the_turbo_preset(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        tile = win.model_page.gpu_tile
        win.language_page.language.setCurrentText("en")
        tile.apply_snapshot(self.SNAP)
        self.assertEqual(tile._recommendation["model_id"],
                         "whisper-large-v3-turbo")
        self.assertNotIn("以廣東話推薦表計", tile.detail_label.text())
        self.assertEqual(tile.apply_btn.text(), "用呢個 →")
        tile.apply_btn.click()
        self.assertEqual(win.model_page.model.currentData(), "whisper-turbo")

    def test_rows_show_vram_requirement_and_fit_badge(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        page = win.models_page
        page.set_gpu_snapshot(self.SNAP)
        row = page.rows["whisper-large-v2-cantonese"]
        self.assertEqual(row["vram"].text(), "最低 2.4 GB · 建議 3.4 GB（估算）")
        self.assertEqual(row["fit"].text(), "夠")
        self.assertFalse(row["fit"].isHidden())
        self.assertEqual(row["fit"].property("state"), "good")
        # a 3 GB card: the same model is 勉強 (>= 最低, < 建議)
        page.set_gpu_snapshot(dict(self.SNAP, total_mib=3000))
        row = page.rows["whisper-large-v2-cantonese"]
        self.assertEqual(row["fit"].text(), "勉強")
        self.assertEqual(row["fit"].property("state"), "tight")
        # 1 GB: 唔夠
        page.set_gpu_snapshot(dict(self.SNAP, total_mib=1000))
        row = page.rows["whisper-large-v2-cantonese"]
        self.assertEqual(row["fit"].text(), "唔夠")
        self.assertEqual(row["fit"].property("state"), "low")
        # an installed custom repo model renders as a row marked 未評估
        win.cfg["model"]["installed"] = [{
            "id": "my-custom-model",
            "engine": "whisper",
            "repo": "someone/my-custom-model",
            "source_dir": self.tmp,
            "languages": ["en"],
            "size_bytes": 123456,
            "builtin": False,
            "label": "My Custom",
        }]
        page.refresh()
        custom = page.rows["my-custom-model"]
        self.assertEqual(custom["status"].text(), "已安裝")
        self.assertEqual(custom["vram"].text(), "VRAM 未評估")
        self.assertEqual(custom["fit"].text(), "未評估")
        self.assertFalse(custom["fit"].isHidden())
        self.assertEqual(custom["fit"].property("state"), "unassessed")

    def test_no_cuda_explains_and_shows_no_fit_badges(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        tile = win.model_page.gpu_tile
        snap = dict(self.SNAP, cuda_usable=False, compute_types=[],
                    cuda_reason="ctranslate2 見唔到 CUDA 裝置")
        tile.apply_snapshot(snap)
        self.assertIn("CUDA 用唔到", tile.cuda_label.text())
        self.assertEqual(tile.rec_label.text(), "計唔到建議")
        self.assertTrue(tile.apply_btn.isHidden())
        row = win.models_page.rows["whisper-large-v2-cantonese"]
        self.assertEqual(row["vram"].text(), "VRAM 未評估")
        self.assertEqual(row["fit"].text(), "")
        self.assertTrue(row["fit"].isHidden())
        self.assertEqual(row["fit"].accessibleName(), "VRAM 適合度：無")
        # explicit float16 still shows its measured requirement, badge hidden
        win.cfg["model"]["compute_type"] = "float16"
        tile.apply_snapshot(snap)
        row = win.models_page.rows["whisper-large-v2-cantonese"]
        self.assertEqual(row["vram"].text(), "最低 4.2 GB · 建議 5.2 GB（估算）")
        self.assertTrue(row["fit"].isHidden())

    def test_no_shortlist_model_fits_message(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        tile = win.model_page.gpu_tile
        tile.apply_snapshot(dict(self.SNAP, total_mib=100, free_mib=100))
        self.assertEqual(tile.rec_label.text(), "冇建議模型夠位")
        self.assertTrue(tile.apply_btn.isHidden())

    def test_refresh_button_triggers_gpu_probe(self):
        calls = []

        def fake_probe():
            calls.append(1)
            return dict(self.SNAP)

        win = self._win()
        self.addCleanup(win.deleteLater)
        tile = win.model_page.gpu_tile
        with mock.patch.object(settings_gui.gpu_info, "probe", fake_probe):
            tile.refresh_btn.click()
            for _ in range(200):
                _pump()
                import time
                time.sleep(0.01)
                if tile._snapshot:
                    break
        self.assertEqual(len(calls), 1)
        self.assertEqual(tile.gpu_label.text(), "NVIDIA GeForce RTX 3080")

    def test_gpu_refresh_preserves_active_install_row(self):
        import threading
        import paths
        original = paths.user_models_dir
        paths.user_models_dir = lambda: self.tmp
        try:
            win = self._win()
            self.addCleanup(win.deleteLater)
            page = win.models_page
            started = threading.Event()
            release = threading.Event()

            class BlockingBackend(FakeBackend):
                def install(self, spec, dest_dir, progress=None, cancel=None):
                    if progress:
                        progress(50, 100, "downloading")
                    started.set()
                    release.wait(timeout=5)
                    super().install(spec, dest_dir, progress, cancel)

            page._backend = BlockingBackend()
            entry = settings_gui.mm.catalog()["whisper-tiny"]
            page._install_entry(entry)
            self.assertTrue(started.wait(timeout=2))
            _pump()
            try:
                page.set_gpu_snapshot(self.SNAP)
                row = page.rows["whisper-tiny"]
                self.assertEqual(row["install_btn"].text(), "取消")
                self.assertFalse(row["bar"].isHidden())
                self.assertIn("下載緊", row["status"].text())
            finally:
                release.set()
                for _ in range(200):
                    _pump()
                    import time
                    time.sleep(0.01)
                    if "whisper-tiny" not in page.installing:
                        break
        finally:
            paths.user_models_dir = original

    def test_normal_install_and_delete_sync_dropdown_and_apply_button(self):
        import paths
        original = paths.user_models_dir
        paths.user_models_dir = lambda: self.tmp
        try:
            win = self._win()
            self.addCleanup(win.deleteLater)
            page = win.models_page
            page._backend = FakeBackend()
            tile = win.model_page.gpu_tile
            win.language_page.language.setCurrentText("en")
            entry = settings_gui.mm.catalog()["whisper-tiny"]
            page._install_entry(entry)
            for _ in range(200):
                _pump()
                import time
                time.sleep(0.01)
                if "whisper-tiny" not in page.installing:
                    break
            self.assertNotEqual(
                win.model_page.model.findData("installed:whisper-tiny"), -1)
            turbo_dir = os.path.join(self.tmp, "whisper-large-v3-turbo")
            os.makedirs(turbo_dir, exist_ok=True)
            win.cfg["model"]["installed"].append({
                "id": "whisper-large-v3-turbo",
                "engine": "whisper",
                "repo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
                "source_dir": turbo_dir,
                "languages": ["en"],
                "size_bytes": 100,
                "builtin": False,
                "label": "Whisper large-v3-turbo",
            })
            tile.apply_snapshot(self.SNAP)
            with mock.patch.object(
                    settings_gui.mr, "preset_options_for",
                    side_effect=lambda cfg, frozen=None: tuple(
                        settings_gui.mr.installed_preset_options(cfg))):
                tile.refresh_apply_button()
                self.assertEqual(tile.apply_btn.text(), "用呢個 →")
                with mock.patch.object(settings_gui.InfoBar, "success"):
                    page._delete("whisper-large-v3-turbo")
                self.assertEqual(tile.apply_btn.text(), "安裝並使用 →")
                self.assertEqual(
                    win.model_page.model.findData(
                        "installed:whisper-large-v3-turbo"), -1)
        finally:
            paths.user_models_dir = original

    def test_cpu_device_note_and_low_free_vram_reminder(self):
        win = self._win()
        self.addCleanup(win.deleteLater)
        tile = win.model_page.gpu_tile
        tile.apply_snapshot(self.SNAP)
        win.model_page.compute.setCurrentText("cpu")
        self.assertIn("而家用 CPU 聽寫", tile.reminder_label.text())
        win.model_page.compute.setCurrentText("cuda")
        self.assertEqual(tile.reminder_label.text(), "")
        tile.apply_snapshot(dict(self.SNAP, free_mib=1024))
        self.assertIn("而家得 1.0 GB 可用", tile.reminder_label.text())
        self.assertIn("低過最低 2.4 GB", tile.reminder_label.text())

    def test_probe_runs_when_the_model_tab_is_shown(self):
        calls = []

        def fake_probe():
            calls.append(1)
            return dict(self.SNAP)

        win = self._win()
        self.addCleanup(win.deleteLater)
        with mock.patch.object(settings_gui.gpu_info, "probe", fake_probe):
            win.select_tab("model")
            for _ in range(200):
                _pump()
                import time
                time.sleep(0.01)
                if win.model_page.gpu_tile._snapshot:
                    break
        self.assertTrue(calls)
        tile = win.model_page.gpu_tile
        self.assertEqual(tile.gpu_label.text(), "NVIDIA GeForce RTX 3080")
        self.assertEqual(
            win.models_page.rows["whisper-large-v2-cantonese"]["fit"].text(),
            "夠")

    def test_install_and_use_selects_the_model_after_the_install(self):
        import paths
        original = paths.user_models_dir
        paths.user_models_dir = lambda: self.tmp
        try:
            win = self._win()
            self.addCleanup(win.deleteLater)
            page = win.models_page
            page._backend = FakeBackend()
            entry = settings_gui.mm.catalog()["whisper-tiny"]
            self.assertIsNone(
                settings_gui.mr.preset_for_catalog("whisper-tiny", win.cfg))
            page.install_and_select(entry)
            for _ in range(200):
                _pump()
                import time
                time.sleep(0.02)
                if "whisper-tiny" not in page.installing:
                    break
            self.assertNotIn("whisper-tiny", page.installing)
            self.assertEqual(win.model_page.model.currentData(),
                             "installed:whisper-tiny")
            self.assertTrue(win.is_dirty())
            # still unsaved: the footer 儲存變更 commits the new preset
            self.assertEqual(win.cfg["model"]["preset"], "sensevoice")
        finally:
            paths.user_models_dir = original


class InstallReprobeGpuTest(unittest.TestCase):
    """Installing/failing a model must refresh the GPU snapshot in both hosts."""

    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(_flush_deleted_windows)

    def test_settings_window_reprobes_gpu_after_done_and_error(self):
        from settings_gui import SettingsWindow
        win = SettingsWindow(os.path.join(self.tmp, "settings.json"))
        self.addCleanup(win.deleteLater)
        page = win.models_page
        with mock.patch.object(
                win.model_page, "start_gpu_probe") as probe, \
                mock.patch.object(settings_gui.InfoBar, "success"), \
                mock.patch.object(settings_gui.InfoBar, "error"):
            page._on_install_done(win.cfg)
            self.assertEqual(probe.call_count, 1)
            page._on_install_error("boom")
            self.assertEqual(probe.call_count, 2)

    def test_onboarding_wizard_reprobes_gpu_after_done_and_error(self):
        from settings_gui import OnboardingWizard
        win = OnboardingWizard(os.path.join(self.tmp, "settings.json"))
        self.addCleanup(win.deleteLater)
        page = win.models_page
        with mock.patch.object(win, "start_gpu_probe") as probe, \
                mock.patch.object(settings_gui.InfoBar, "success"), \
                mock.patch.object(settings_gui.InfoBar, "error"):
            page._on_install_done(win.cfg)
            self.assertEqual(probe.call_count, 1)
            page._on_install_error("boom")
            self.assertEqual(probe.call_count, 2)


class OnboardingWizardTest(unittest.TestCase):
    """Ticket 02: the 4-step first-run OnboardingWizard UI and flow."""

    SNAP = {
        "ok": True,
        "name": "NVIDIA GeForce RTX 3080",
        "total_mib": 10240,
        "free_mib": 5500,
        "cuda_usable": True,
        "cuda_reason": "",
        "compute_types": ["bfloat16", "float16", "float32", "int8",
                          "int8_bfloat16", "int8_float16", "int8_float32"],
        "error": "",
    }

    def setUp(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        _ensure_app()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(_flush_deleted_windows)
        self.cfg_path = os.path.join(self.tmp, "settings.json")

    def _saved_cfg(self):
        with open(self.cfg_path, encoding="utf-8") as f:
            return json.load(f)

    def _write_cfg(self, *, installed=None, hotkey=None, device=None):
        import settings as settings_mod
        cfg = settings_mod.load_settings(self.cfg_path)
        if installed:
            cfg["model"]["installed"] = installed
            cfg["model"]["preset"] = "installed:" + installed[-1]["id"]
        if hotkey is not None:
            cfg["hotkey"] = dict(hotkey)
        if device is not None:
            cfg["recording"]["device"] = device
        settings_mod.save_settings(self.cfg_path, cfg)
        return cfg

    def _installed_entry(self, model_id="whisper-tiny", label="Whisper tiny"):
        model_dir = os.path.join(self.tmp, model_id)
        os.makedirs(model_dir, exist_ok=True)
        return {
            "id": model_id,
            "engine": "whisper",
            "repo": "Systran/faster-whisper-"
                    + model_id.replace("whisper-", ""),
            "source_dir": model_dir,
            "languages": ["多語言"],
            "size_bytes": 75_000_000,
            "builtin": False,
            "label": label,
        }

    def _wizard(self, **kwargs):
        from settings_gui import OnboardingWizard
        win = OnboardingWizard(self.cfg_path, **kwargs)
        self.addCleanup(win.deleteLater)
        return win

    def test_steps_switch_forward_and_back_with_installed_model(self):
        self._write_cfg(installed=[self._installed_entry()])
        win = self._wizard()
        self.assertEqual(win.objectName(), "OnboardingWizard")
        self.assertEqual(win.windowTitle(), "WhisperTrad 新手導覽")
        self.assertEqual(win.minimumSize().width(), 780)
        self.assertEqual(win.minimumSize().height(), 560)
        self.assertEqual(win.step_stack.count(), 4)
        self.assertEqual(win.step_stack.currentIndex(), 0)
        self.assertEqual(win.step_label.text(), "步驟 1 / 4")
        self.assertEqual(win.next_button.text(), "開始設定 →")
        self.assertTrue(win.next_button.isEnabled())
        self.assertTrue(win.skip_button.isEnabled())
        self.assertFalse(win.skip_button.isHidden())
        self.assertTrue(win.back_button.isHidden())

        win.next_step()
        self.assertEqual(win.step_stack.currentIndex(), 1)
        self.assertEqual(win.step_label.text(), "步驟 2 / 4")
        self.assertEqual(win.next_button.text(), "下一步 →")
        self.assertTrue(win.next_button.isEnabled())
        self.assertFalse(win.skip_button.isHidden())
        self.assertFalse(win.back_button.isHidden())

        win.next_step()
        self.assertEqual(win.step_stack.currentIndex(), 2)
        self.assertEqual(win.step_label.text(), "步驟 3 / 4")
        self.assertEqual(win.next_button.text(), "下一步 →")
        self.assertTrue(win.next_button.isEnabled())

        win.next_step()
        self.assertEqual(win.step_stack.currentIndex(), 3)
        self.assertEqual(win.step_label.text(), "步驟 4 / 4")
        self.assertEqual(win.next_button.text(), "完成")
        self.assertTrue(win.next_button.isEnabled())
        self.assertTrue(win.skip_button.isHidden())
        self.assertFalse(win.back_button.isHidden())

        win.prev_step()
        self.assertEqual(win.step_stack.currentIndex(), 2)
        self.assertEqual(win.step_label.text(), "步驟 3 / 4")
        self.assertFalse(win.skip_button.isHidden())
        win.prev_step()
        self.assertEqual(win.step_stack.currentIndex(), 1)
        self.assertEqual(win.step_label.text(), "步驟 2 / 4")
        win.prev_step()
        self.assertEqual(win.step_stack.currentIndex(), 0)
        self.assertEqual(win.step_label.text(), "步驟 1 / 4")
        self.assertTrue(win.back_button.isHidden())

    def test_step1_gate_blocks_without_local_model_and_skip_stays_enabled(self):
        win = self._wizard()
        win.set_step(1)
        self.assertEqual(win.step_stack.currentIndex(), 1)
        self.assertEqual(win.step_label.text(), "步驟 2 / 4")
        self.assertFalse(win.next_button.isEnabled())
        self.assertTrue(win.skip_button.isEnabled())
        self.assertFalse(win.skip_button.isHidden())
        self.assertFalse(win.model_gate_hint.isHidden())
        self.assertEqual(
            win.model_gate_hint.text(),
            "請先下載至少一個模型，或按『稍後再設定』略過")
        self.assertEqual(win.models_page.caption_text(), "模型庫")
        self.assertTrue(win.models_page.rows)
        self.assertTrue(win.models_page.search.placeholderText())
        self.assertTrue(win.models_page.repo_input.placeholderText())
        win.next_step()
        self.assertEqual(win.step_stack.currentIndex(), 1)
        self.assertFalse(win.next_button.isEnabled())

    def test_model_install_enables_gate_persists_preset_and_calls_callback_once(
            self):
        calls = []
        win = self._wizard(on_model_installed=lambda: calls.append(1))
        win.set_step(1)
        self.assertFalse(win.next_button.isEnabled())
        cfg = win._store.get()
        cfg["model"]["installed"].append(self._installed_entry())
        with mock.patch.object(settings_gui.InfoBar, "success"):
            win.models_page._on_install_done(cfg)
        self.assertTrue(win.next_button.isEnabled())
        self.assertTrue(win.model_gate_hint.isHidden())
        self.assertEqual(win.cfg["model"]["preset"], "installed:whisper-tiny")
        saved = self._saved_cfg()
        self.assertEqual(saved["model"]["preset"], "installed:whisper-tiny")
        self.assertEqual(saved["model"]["backend"], "whisper")
        self.assertEqual(len(calls), 1)
        # the warmup callback is one-shot per wizard session
        win._on_model_installed_hook("whisper-tiny")
        self.assertEqual(len(calls), 1)
        win.next_step()
        self.assertEqual(win.step_stack.currentIndex(), 2)

    def test_skip_without_model_persists_completed_and_keeps_settings(self):
        custom_hotkey = {"ctrl": True, "alt": True, "shift": False,
                         "win": False, "vk": 0x41}
        self._write_cfg(hotkey=custom_hotkey, device="Mic One")
        win = self._wizard()
        win.set_step(1)
        self.assertFalse(win.next_button.isEnabled())
        win.skip()
        self.assertTrue(win._finished)
        saved = self._saved_cfg()
        self.assertIs(saved["general"]["onboarding_completed"], True)
        self.assertEqual(saved["hotkey"], custom_hotkey)
        self.assertEqual(saved["recording"]["device"], "Mic One")

    def test_close_event_completes_and_keeps_installed_model_and_hotkey(self):
        custom_hotkey = {"ctrl": True, "alt": False, "shift": True,
                         "win": False, "vk": 0x42}
        self._write_cfg(installed=[self._installed_entry()],
                        hotkey=custom_hotkey, device="Mic One")
        win = self._wizard()
        win.show()
        win.set_step(1)
        _pump()
        win.close()
        _pump()
        self.assertTrue(win._finished)
        saved = self._saved_cfg()
        self.assertIs(saved["general"]["onboarding_completed"], True)
        self.assertEqual(saved["model"]["preset"], "installed:whisper-tiny")
        self.assertEqual(len(saved["model"]["installed"]), 1)
        self.assertEqual(saved["hotkey"], custom_hotkey)
        self.assertEqual(saved["recording"]["device"], "Mic One")

    def test_step2_next_persists_hotkey_and_device_and_updates_tutorial(self):
        devices = [{"index": 1, "name": "Mic One"},
                   {"index": 2, "name": "Mic Two"}]
        self._write_cfg(installed=[self._installed_entry()])
        with mock.patch.object(settings_gui.audio_io, "list_input_devices",
                               return_value=devices):
            win = self._wizard()
        win.set_step(2)
        self.assertEqual(win.device.itemText(0), "預設麥克風")
        self.assertEqual(win.device.itemData(0), "default")
        self.assertEqual(win.device.currentText(), "default")
        self.assertEqual(win.device.displayText(), "預設麥克風")
        new_hotkey = {"ctrl": True, "alt": True, "shift": False,
                      "win": False, "vk": 0x41}
        win.hotkey.set_combo(new_hotkey)
        win.device.setCurrentText("Mic One")
        self.assertEqual(win.device.currentText(), "Mic One")
        self.assertEqual(self._saved_cfg()["recording"]["device"], "default")
        win.next_button.click()
        _pump()
        self.assertEqual(win.step_stack.currentIndex(), 3)
        saved = self._saved_cfg()
        self.assertEqual(saved["hotkey"], new_hotkey)
        self.assertEqual(saved["recording"]["device"], "Mic One")
        tutorial = win.tutorial_label.text()
        self.assertIn(win.hotkey.display_text(), tutorial)
        self.assertIn("Ctrl + Alt + A", tutorial)
        self.assertIn("按住", tutorial)
        self.assertIn("雙擊", tutorial)
        self.assertIn("系統匣", tutorial)
        self.assertNotIn("未下載模型", win.trial_hint.text())

    def test_step3_trial_focus_autostart_default_and_finish(self):
        calls = []
        win = self._wizard(on_complete=lambda: calls.append(1))
        win.set_step(3)
        self.assertIsInstance(win.trial_input, settings_gui.LineEdit)
        self.assertNotEqual(win.trial_input.focusPolicy(),
                            QtCore.Qt.FocusPolicy.NoFocus)
        self.assertIn("未下載模型", win.trial_hint.text())
        self.assertFalse(win.autostart_switch.isChecked())
        win.show()
        win.activateWindow()
        win.trial_input.setFocus(QtCore.Qt.FocusReason.TabFocusReason)
        _pump()
        self.assertTrue(win.trial_input.hasFocus())
        win.autostart_switch.setChecked(True)
        self.assertEqual(win.autostart_tile.value_text(), "開")
        with mock.patch.object(
                settings_gui.autostart, "apply_intent") as apply_intent:
            win.finish()
        apply_intent.assert_called_once_with(enabled=True, sync_task=True)
        saved = self._saved_cfg()
        self.assertIs(saved["general"]["onboarding_completed"], True)
        self.assertIs(saved["general"]["start_at_login"], True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(win._finished)

    def test_finish_autostart_failure_surfaces_error_without_crashing(self):
        win = self._wizard()
        win.set_step(3)
        with mock.patch.object(
                settings_gui.autostart, "apply_intent",
                side_effect=RuntimeError("denied")), \
                mock.patch.object(settings_gui.InfoBar, "error") as error:
            win.finish()
        self.assertTrue(error.called)
        self.assertIs(self._saved_cfg()["general"]["onboarding_completed"],
                      True)

    def test_welcome_gpu_probe_is_async_and_updates_step2_recommendation(self):
        import threading
        import time
        release = threading.Event()

        def slow_probe():
            release.wait(2)
            return dict(self.SNAP)

        with mock.patch.object(settings_gui.gpu_info, "probe", slow_probe):
            win = self._wizard()
            # constructing the wizard did not block on nvidia-smi
            self.assertFalse(win._gpu_snapshot)
            self.assertIn("檢查緊 GPU", win.gpu_status_label.text())
            release.set()
            for _ in range(200):
                _pump()
                time.sleep(0.01)
                if win._gpu_snapshot:
                    break
        self.assertEqual(win._gpu_snapshot["name"],
                         "NVIDIA GeForce RTX 3080")
        status = win.gpu_status_label.text()
        self.assertIn("NVIDIA GeForce RTX 3080", status)
        self.assertIn("10.0 GB", status)
        self.assertIn("5.4 GB", status)
        self.assertIn("CUDA 可用", status)
        self.assertIn("Whisper large-v2 (Cantonese)",
                      win.recommendation_label.text())
        row = win.models_page.rows["whisper-large-v2-cantonese"]
        self.assertEqual(row["fit"].text(), "夠")


if __name__ == "__main__":
    unittest.main()
