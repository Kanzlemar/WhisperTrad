# Tests for the press-latency recorder (spec: .scratch/mic-start-latency).
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import audio_io  # noqa: E402
import timing  # noqa: E402


class PressRecorderTest(unittest.TestCase):
    def setUp(self):
        timing.reset()
        self.addCleanup(timing.reset)
        self.lines = []

    def test_summary_carries_every_mark_in_order(self):
        timing.begin(0x5B)
        timing.mark("press")
        timing.mark("open_native")
        timing.mark("bubble")
        press = timing.finish(self.lines.append)
        self.assertIsNotNone(press)
        self.assertEqual(len(self.lines), 1)
        line = self.lines[0]
        self.assertRegex(line, r"^T press vk=0x5B ")
        self.assertLess(line.index("press="), line.index("open_native="))
        self.assertLess(line.index("open_native="), line.index("bubble="))
        self.assertIn("total=", line)
        self.assertTrue(line.endswith("ms"))

    def test_no_press_means_every_call_is_a_no_op(self):
        timing.mark("press")          # must not raise
        self.assertIsNone(timing.current())
        self.assertIsNone(timing.finish(self.lines.append))
        self.assertEqual(self.lines, [])

    def test_finish_closes_the_press_exactly_once(self):
        timing.begin(0x5B)
        timing.finish(self.lines.append)
        timing.finish(self.lines.append)
        self.assertEqual(len(self.lines), 1)
        self.assertIsNone(timing.current())

    def test_begin_uses_the_hook_entry_as_zero(self):
        import re
        import time
        t_hook_in = time.perf_counter() - 0.05   # hook saw the key 50 ms ago
        timing.begin(0x5B, hook_in_t=t_hook_in)
        timing.mark("chord")
        timing.finish(self.lines.append)
        total = float(re.search(r"total=([\d.]+)ms", self.lines[0]).group(1))
        self.assertGreater(total, 40.0)

    def test_a_new_press_replaces_a_stale_one(self):
        timing.begin(0x11)
        timing.begin(0x5B)
        self.assertEqual(timing.current().vk, 0x5B)

    def test_a_stale_worker_cannot_close_the_press_that_replaced_it(self):
        stale = timing.begin(0x11)
        timing.begin(0x5B)
        self.assertIsNone(timing.finish(self.lines.append, stale))
        self.assertEqual(self.lines, [])
        self.assertIsNotNone(timing.current())   # the newer press survives


class PressPathSegmentsTest(unittest.TestCase):
    """Ticket 01: the capture ladder must report where the time went."""

    def setUp(self):
        timing.reset()
        self.addCleanup(timing.reset)
        self.lines = []

    def _fake_sd(self):
        if "sounddevice" in sys.modules:
            del sys.modules["sounddevice"]
        fake = mock.Mock()
        fake.query_devices.return_value = [
            {"name": "Mic", "hostapi": 0, "max_input_channels": 1,
             "default_samplerate": 48000}]
        fake.query_hostapis.return_value = []

        def _input(**kwargs):
            if kwargs.get("samplerate") == 16000:
                raise Exception("invalid sample rate")
            return mock.Mock()

        fake.InputStream.side_effect = _input
        sys.modules["sounddevice"] = fake

    def test_ladder_segments_land_in_one_line(self):
        with mock.patch.dict(sys.modules):
            self._fake_sd()
            timing.begin(0x5B)
            audio_io.open_capture("Mic", 16000)
            timing.mark("bubble")
            timing.finish(self.lines.append)
        line = self.lines[0]
        for name in ("query_devices", "resolve", "open_requested_failed",
                     "query_native", "open_native", "bubble"):
            self.assertIn(name + "=", line)
        # a failed attempt is named as one, so a 3 s failure cannot hide as
        # a 40 ms success in the summary
        self.assertNotIn(" open_requested=", line)
        self.assertLess(line.index("open_requested_failed="),
                        line.index("open_native="))

    def test_recorder_start_marks_stream_start(self):
        with mock.patch.dict(sys.modules):
            self._fake_sd()
            timing.begin(0x5B)
            audio_io.Recorder(log=lambda msg: None).start(
                device="Mic", sample_rate=16000)
            timing.finish(self.lines.append)
        self.assertIn("stream_start=", self.lines[0])


if __name__ == "__main__":
    unittest.main()
