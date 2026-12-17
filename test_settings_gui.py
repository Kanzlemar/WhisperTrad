# Tests for the settings GUI's testable seams (no GUI rendering, no real mic).
#
# _MicTest drives a fake input stream + fake playback so the capture/metre/play
# choreography is unit-testable without a sound card. backend_label lives in
# settings and is covered in test_settings; here we only exercise the mic-test
# control flow.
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


def _teardown_app():
    """Drain events only. The module-level QApplication is never deleted."""
    global _app
    app = QtCore.QCoreApplication.instance()
    if app is not None:
        app.processEvents()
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
        return SettingsWindow(os.path.join(tmp, "settings.json"))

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
        return SettingsWindow(os.path.join(tmp, "settings.json"))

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
        return SettingsWindow(os.path.join(tmp, "settings.json"))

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


def wait(cond, timeout=15):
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


if __name__ == "__main__":
    unittest.main()
