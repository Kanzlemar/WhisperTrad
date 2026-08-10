# Tests for the session module. The record->deliver orchestration is exercised
# through its public interface with fake adapters — no audio, no win32.
import copy
import unittest

import settings as settings_mod
from session import Session
from transcriber import Transcript


def make_cfg(preset="whisper-small", language="en", convert=True):
    cfg = copy.deepcopy(settings_mod.DEFAULTS)
    cfg["model"]["preset"] = preset
    cfg["language"] = language
    cfg["convert_to_traditional"] = convert
    return cfg


class FakeRecorder:
    def __init__(self, save_result=True, start_error=None):
        self.started = []
        self.stopped = 0
        self.save_result = save_result
        self.start_error = start_error
        self.saved_path = None

    def start(self, device, sample_rate):
        if self.start_error:
            raise self.start_error
        self.started.append((device, sample_rate))

    def stop(self):
        self.stopped += 1

    def save_wav(self, path):
        self.saved_path = path
        return self.save_result


class FakeTranscriber:
    def __init__(self, transcript=None, error=None):
        self.transcript = transcript or Transcript("hello", "en", "Whisper small")
        self.error = error
        self.calls = []

    def transcribe(self, wav, cfg):
        self.calls.append((wav, cfg))
        if self.error:
            raise self.error
        return self.transcript


class FakeConverter:
    def __init__(self):
        self.calls = []

    def convert(self, text):
        self.calls.append(text)
        return "conv:" + text


class FakeDeliver:
    def __init__(self):
        self.calls = []

    def deliver(self, text, mode):
        self.calls.append((text, mode))
        return mode


class Notifier:
    def __init__(self):
        self.logs = []
        self.bubbles = []
        self.hides = 0

    def log(self, msg):
        self.logs.append(msg)

    def bubble(self, mode, text="", hold_s=0):
        self.bubbles.append((mode, text, hold_s))

    def hide_bubble(self):
        self.hides += 1


class Rig:
    def __init__(self, recorder=None, transcriber=None, converter=None,
                 cfg=None, runner=None):
        self.recorder = recorder or FakeRecorder()
        self.transcriber = transcriber or FakeTranscriber()
        self.converter = converter or FakeConverter()
        self.notifier = Notifier()
        self.deliver = FakeDeliver()
        self.cfg = cfg or make_cfg()
        self.runner = runner
        self.session = Session(
            recorder=self.recorder,
            transcriber=self.transcriber,
            converter=self.converter,
            deliver=self.deliver.deliver,
            settings_getter=lambda: self.cfg,
            log=self.notifier.log,
            bubble=self.notifier.bubble,
            hide_bubble=self.notifier.hide_bubble,
            wav_scratch="scratch.wav",
            run_in_background=self.runner,
        )


class StartStopTest(unittest.TestCase):
    def test_start_records_and_marks_session(self):
        r = Rig()
        self.assertTrue(r.session.start())
        self.assertTrue(r.session.recording)
        self.assertEqual(r.recorder.started, [("default", 16000)])

    def test_start_passes_configured_device_and_rate(self):
        cfg = make_cfg()
        cfg["recording"]["device"] = "Mic"
        cfg["recording"]["sample_rate"] = 44100
        r = Rig(cfg=cfg)
        r.session.start()
        self.assertEqual(r.recorder.started, [("Mic", 44100)])

    def test_start_failure_bubbles_error_and_returns_false(self):
        r = Rig(recorder=FakeRecorder(start_error=OSError("no mic")))
        self.assertFalse(r.session.start())
        self.assertFalse(r.session.recording)
        self.assertEqual(r.notifier.bubbles[-1][0], "error")

    def test_discard_stops_and_hides(self):
        r = Rig()
        r.session.start()
        r.session.discard()
        self.assertFalse(r.session.recording)
        self.assertEqual(r.recorder.stopped, 1)
        self.assertEqual(r.notifier.hides, 1)


class PipelineTest(unittest.TestCase):
    def test_stop_and_deliver_delivers_exactly_once_with_label(self):
        r = Rig()
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.deliver.calls, [("hello", "paste")])
        self.assertEqual(r.recorder.saved_path, "scratch.wav")
        done = [b for b in r.notifier.bubbles if b[0] == "done"]
        self.assertEqual(done, [("done", "已貼入 · Whisper small", 1.8)])
        self.assertFalse(r.session.busy)

    def test_no_audio_yields_error_not_deliver(self):
        r = Rig(recorder=FakeRecorder(save_result=False))
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.deliver.calls, [])
        self.assertNotIn("done", [b[0] for b in r.notifier.bubbles])

    def test_empty_text_yields_error_not_deliver(self):
        t = Transcript("", "en", "Whisper small")
        r = Rig(transcriber=FakeTranscriber(transcript=t))
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.deliver.calls, [])
        self.assertEqual(r.notifier.bubbles[-1][0], "error")

    def test_chinese_text_runs_through_converter(self):
        t = Transcript("简体", "zh", "SenseVoice")
        r = Rig(transcriber=FakeTranscriber(transcript=t))
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.converter.calls, ["简体"])
        self.assertEqual(r.deliver.calls, [("conv:简体", "paste")])

    def test_english_skips_converter(self):
        r = Rig()
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.converter.calls, [])

    def test_transcribe_error_bubbles_and_clears_busy(self):
        r = Rig(transcriber=FakeTranscriber(error=RuntimeError("boom")))
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.deliver.calls, [])
        self.assertEqual(r.notifier.bubbles[-1][0], "error")
        self.assertFalse(r.session.busy)

    def test_type_mode_forwards_text_untouched_with_type(self):
        t = Transcript("你好\n世界\r", "yue", "SenseVoice")
        cfg = make_cfg(language="yue")
        cfg["delivery_mode"] = "type"
        r = Rig(transcriber=FakeTranscriber(transcript=t), cfg=cfg)
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.deliver.calls, [("conv:你好\n世界\r", "type")])
        done = [b for b in r.notifier.bubbles if b[0] == "done"]
        self.assertEqual(done, [("done", "已輸入 · SenseVoice", 1.8)])

    def test_paste_mode_keeps_newlines_untouched(self):
        t = Transcript("你好\n世界", "yue", "SenseVoice")
        cfg = make_cfg(language="yue")
        cfg["delivery_mode"] = "paste"
        r = Rig(transcriber=FakeTranscriber(transcript=t), cfg=cfg)
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.deliver.calls, [("conv:你好\n世界", "paste")])


class BusyGuardTest(unittest.TestCase):
    def test_second_stop_while_busy_is_a_noop(self):
        captured = []

        def capture(fn):
            captured.append(fn)

        r = Rig(runner=capture)
        r.session.start()
        r.session.stop_and_deliver()  # busy=True, worker captured
        self.assertTrue(r.session.busy)
        r.session.stop_and_deliver()  # ignored
        self.assertEqual(len(captured), 1)
        captured[0]()
        self.assertFalse(r.session.busy)
        self.assertEqual(r.deliver.calls, [("hello", "paste")])


if __name__ == "__main__":
    unittest.main()
