# Tests for the settings GUI's testable seams (no GUI rendering, no real mic).
#
# _MicTest drives a fake input stream + fake playback so the capture/metre/play
# choreography is unit-testable without a sound card. backend_label lives in
# settings and is covered in test_settings; here we only exercise the mic-test
# control flow.
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6 import QtCore  # noqa: E402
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
    global _app
    if _app is not None:
        import shiboken6
        app = QtCore.QCoreApplication.instance()
        if app is not None:
            app.processEvents()
            shiboken6.delete(app)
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


if __name__ == "__main__":
    unittest.main()