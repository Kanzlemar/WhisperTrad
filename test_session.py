# Tests for the session module. The record->deliver orchestration is exercised
# through its public interface with fake adapters — no audio, no win32, and no
# real settings module (every policy decision is an explicit fake).
import copy
import unittest

import settings as settings_mod  # only for building cfg fixtures
from session import Session
from transcriber import Transcript


def make_cfg(preset="whisper-small", language="en", convert=True):
    cfg = copy.deepcopy(settings_mod.DEFAULTS)
    cfg["model"]["preset"] = preset
    cfg["language"] = language
    cfg["convert_to_traditional"] = convert
    return cfg


class FakePolicy:
    """A policy callable that records every invocation and answers via `fn`."""

    def __init__(self, fn):
        self._fn = fn
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        return self._fn(*args)


def make_default_policies(cfg):
    """Trivial passthroughs over the cfg fixture (not the settings module)."""
    return {
        "recording_params": FakePolicy(
            lambda c: (c["recording"]["device"], c["recording"]["sample_rate"])),
        "should_convert": FakePolicy(
            lambda c, lang: bool(c["convert_to_traditional"] and lang)
            and (lang.startswith("zh") or lang.startswith("yue"))),
        "delivery_mode": FakePolicy(lambda c: c.get("delivery_mode", "paste")),
    }


class FakeRecorder:
    def __init__(self, save_result=True, start_error=None, audio_data=None):
        self.started = []
        self.stopped = 0
        self.save_result = save_result
        self.start_error = start_error
        self.saved_path = None
        self.audio_data = audio_data

    def start(self, device, sample_rate):
        if self.start_error:
            raise self.start_error
        self.started.append((device, sample_rate))

    def stop(self):
        self.stopped += 1

    def save_wav(self, path):
        self.saved_path = path
        return self.save_result

    def get_audio(self):
        return self.audio_data


class ObserverRecorder(FakeRecorder):
    """A fake recorder that snapshots the session's public state when it closes.

    The session's contract is that a press the user already released is never
    published as ``recording``; the only moment observable from outside is the
    moment the mic is closed, so the state is read there.
    """

    def __init__(self):
        super().__init__()
        self.rig = None
        self.state_at_stop = []

    def stop(self):
        super().stop()
        if self.rig is not None:
            session = self.rig.session
            self.state_at_stop.append((session.state, session.recording))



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
                 cfg=None, runner=None, policies=None):
        self.recorder = recorder or FakeRecorder()
        self.transcriber = transcriber or FakeTranscriber()
        self.converter = converter or FakeConverter()
        self.notifier = Notifier()
        self.deliver = FakeDeliver()
        self.cfg = cfg or make_cfg()
        self.runner = runner
        self.policies = policies or make_default_policies(self.cfg)
        self.session = Session(
            recorder=self.recorder,
            transcriber=self.transcriber,
            converter=self.converter,
            deliver=self.deliver.deliver,
            settings_getter=lambda: self.cfg,
            recording_params=self.policies["recording_params"],
            should_convert=self.policies["should_convert"],
            delivery_mode=self.policies["delivery_mode"],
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

    def test_start_asks_the_injected_recording_policy(self):
        r = Rig()
        r.session.start()
        self.assertEqual(r.policies["recording_params"].calls, [(r.cfg,)])

    def test_start_passes_configured_device_and_rate(self):
        r = Rig(policies={
            "recording_params": FakePolicy(lambda c: ("Mic", 44100)),
            "should_convert": FakePolicy(lambda c, lang: False),
            "delivery_mode": FakePolicy(lambda c: "paste"),
        })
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


class DeferredRunner:
    """A run_in_background that parks the worker until the test runs it."""

    def __init__(self):
        self.fns = []

    def __call__(self, fn):
        self.fns.append(fn)

    def run_all(self):
        fns, self.fns = self.fns, []
        for fn in fns:
            fn()


class AsyncStartTest(unittest.TestCase):
    """ADR-0007: the open must not block the keyboard hook's thread."""

    def setUp(self):
        self.runner = DeferredRunner()
        self.r = Rig(runner=self.runner)
        self.session = self.r.session

    def test_start_async_returns_before_the_mic_is_open(self):
        self.assertTrue(self.session.start_async())
        self.assertEqual(self.session.state, "opening")
        self.assertFalse(self.session.recording)
        self.assertEqual(self.r.recorder.started, [])

    def test_worker_publishes_recording_and_calls_ready(self):
        ready = []
        self.session.start_async(on_ready=lambda: ready.append(1))
        self.runner.run_all()
        self.assertEqual(self.session.state, "recording")
        self.assertTrue(self.session.recording)
        self.assertEqual(ready, [1])

    def test_release_while_opening_cancels_and_releases_the_mic(self):
        self.session.start_async()
        self.assertTrue(self.session.stop_if_opening())
        self.assertEqual(self.session.state, "idle")
        self.assertFalse(self.session.recording)
        self.assertEqual(self.r.notifier.bubbles[-1][0], "error")
        self.runner.run_all()             # the late open lands anyway
        self.assertEqual(self.r.recorder.stopped, 1)   # and is released
        self.assertEqual(self.session.state, "idle")

    def test_stop_if_opening_is_a_no_op_once_recording(self):
        self.session.start_async()
        self.runner.run_all()
        self.assertFalse(self.session.stop_if_opening())

    def test_second_start_while_opening_is_refused(self):
        self.session.start_async()
        self.assertFalse(self.session.start_async())

    def test_failed_open_returns_to_idle(self):
        self.r = Rig(recorder=FakeRecorder(start_error=OSError("no mic")),
                     runner=self.runner)
        self.r.session.start_async()
        self.runner.run_all()
        self.assertEqual(self.r.session.state, "idle")
        self.assertFalse(self.r.session.recording)

    def test_retry_while_the_open_is_in_flight_is_refused(self):
        self.session.start_async()
        self.session.stop_if_opening()
        # the first open has not landed yet: a second one would share the
        # recorder and the stale worker would stop the newer stream
        self.assertFalse(self.session.start_async())
        self.assertEqual(self.session.state, "idle")

    def test_stop_and_deliver_during_opening_cancels_instead_of_delivering(self):
        self.session.start_async()
        self.session.stop_and_deliver()
        self.assertFalse(self.session.busy)
        self.assertEqual(self.r.deliver.calls, [])
        self.assertEqual(self.session.state, "idle")
        self.runner.run_all()               # the late open lands anyway
        self.assertEqual(self.r.recorder.stopped, 1)   # and is released
        self.assertFalse(self.session.recording)
        self.assertEqual(self.session.state, "idle")


    def test_a_cancelled_open_never_publishes_recording(self):
        # A release that lands mid-open must close the mic and drop the press.
        # Publishing RECORDING even briefly would let a later stop deliver an
        # empty transcript, which ADR-0007 explicitly forbids.
        recorder = ObserverRecorder()
        self.r = Rig(recorder=recorder, runner=self.runner)
        recorder.rig = self.r
        self.session = self.r.session

        self.session.start_async()
        self.assertTrue(self.session.stop_if_opening())
        self.runner.run_all()               # the late open lands anyway

        self.assertEqual(recorder.state_at_stop, [("idle", False)])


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

    def test_shaper_interface_called_directly(self):
        class FakeShaper:
            def __init__(self):
                self.calls = []

            def shape(self, text, language, cfg):
                self.calls.append((text, language, cfg))
                return "shaped:" + text

        shaper = FakeShaper()
        t = Transcript("简体", "zh", "SenseVoice")
        r = Rig(transcriber=FakeTranscriber(transcript=t), converter=shaper)
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(len(shaper.calls), 1)
        self.assertEqual(shaper.calls[0][0], "简体")
        self.assertEqual(shaper.calls[0][1], "zh")
        self.assertEqual(r.deliver.calls, [("shaped:简体", "paste")])

    def test_convert_policy_false_skips_converter(self):
        """The injected should_convert decides the route, not the language."""
        t = Transcript("简体", "zh", "SenseVoice")
        r = Rig(transcriber=FakeTranscriber(transcript=t),
                policies={
                    "recording_params": FakePolicy(lambda c: ("default", 16000)),
                    "should_convert": FakePolicy(lambda c, lang: False),
                    "delivery_mode": FakePolicy(lambda c: "paste"),
                })
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.converter.calls, [])
        self.assertEqual(r.deliver.calls, [("简体", "paste")])

    def test_convert_policy_sees_language_and_cfg(self):
        t = Transcript("简体", "zh", "SenseVoice")
        r = Rig(transcriber=FakeTranscriber(transcript=t))
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.policies["should_convert"].calls, [(r.cfg, "zh")])

    def test_english_skips_converter(self):
        r = Rig()
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.converter.calls, [])
        self.assertEqual(r.policies["should_convert"].calls, [(r.cfg, "en")])

    def test_transcribe_error_bubbles_and_clears_busy(self):
        r = Rig(transcriber=FakeTranscriber(error=RuntimeError("boom")))
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.deliver.calls, [])
        self.assertEqual(r.notifier.bubbles[-1][0], "error")
        self.assertFalse(r.session.busy)

    def test_type_mode_forwards_text_untouched_with_type(self):
        t = Transcript("你好\n世界\r", "yue", "SenseVoice")
        r = Rig(transcriber=FakeTranscriber(transcript=t),
                policies={
                    "recording_params": FakePolicy(lambda c: ("default", 16000)),
                    "should_convert": FakePolicy(lambda c, lang: True),
                    "delivery_mode": FakePolicy(lambda c: "type"),
                })
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.deliver.calls, [("conv:你好\n世界\r", "type")])
        done = [b for b in r.notifier.bubbles if b[0] == "done"]
        self.assertEqual(done, [("done", "已輸入 · SenseVoice", 1.8)])

    def test_paste_mode_keeps_newlines_untouched(self):
        t = Transcript("你好\n世界", "yue", "SenseVoice")
        r = Rig(transcriber=FakeTranscriber(transcript=t))
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.deliver.calls, [("conv:你好\n世界", "paste")])

    def test_delivery_mode_fake_controls_delivery(self):
        r = Rig(policies={
            "recording_params": FakePolicy(lambda c: ("default", 16000)),
            "should_convert": FakePolicy(lambda c, lang: False),
            "delivery_mode": FakePolicy(lambda c: "type"),
        })
        r.session.start()
        r.session.stop_and_deliver()
        self.assertEqual(r.policies["delivery_mode"].calls, [(r.cfg,)])
        self.assertEqual(r.deliver.calls, [("hello", "type")])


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

    def test_warming_up_reflects_transcriber_state(self):
        r = Rig()
        self.assertFalse(r.session.warming_up)
        r.transcriber.warming_up = True
        self.assertTrue(r.session.warming_up)
        r.transcriber.warming_up = False
        self.assertFalse(r.session.warming_up)


class InMemoryAudioFlowTest(unittest.TestCase):
    def test_in_memory_audio_bypasses_save_wav_and_passes_array_to_transcriber(self):
        import numpy as np
        fake_audio = np.array([0.1, 0.2, 0.3], dtype=np.float32)
        rec = FakeRecorder(audio_data=fake_audio)
        r = Rig(recorder=rec)
        r.session.start()
        r.session.stop_and_deliver()
        # save_wav should NOT have been called!
        self.assertIsNone(rec.saved_path)
        # Transcriber should have received the in-memory array directly
        self.assertEqual(len(r.transcriber.calls), 1)
        passed_audio, cfg = r.transcriber.calls[0]
        self.assertIs(passed_audio, fake_audio)
        self.assertEqual(r.deliver.calls, [("hello", "paste")])

    def test_in_memory_empty_audio_triggers_error_bubble_without_transcribing(self):
        import numpy as np
        rec = FakeRecorder(audio_data=np.array([], dtype=np.float32))
        r = Rig(recorder=rec)
        r.session.start()
        r.session.stop_and_deliver()
        self.assertIsNone(rec.saved_path)
        self.assertEqual(r.transcriber.calls, [])
        self.assertEqual(r.deliver.calls, [])
        self.assertIn(("error", "", 2.5), r.notifier.bubbles)


class LivePreviewTest(unittest.TestCase):
    def test_preview_loop_shapes_and_emits_draft_then_stops_on_discard(self):
        import numpy as np
        previews = []

        class PreviewRecorder(FakeRecorder):
            sample_rate = 16000

            def snapshot_audio(self, max_seconds=None):
                return np.full(16000, 0.2, dtype=np.float32)

        class PreviewTranscriber(FakeTranscriber):
            def transcribe_preview(self, audio, cfg):
                return Transcript("简体", "zh", "Whisper small")

        session = Session(
            recorder=PreviewRecorder(),
            transcriber=PreviewTranscriber(),
            converter=FakeConverter(),
            deliver=lambda t, m: m,
            settings_getter=lambda: make_cfg(),
            recording_params=lambda c: ("default", 16000),
            should_convert=lambda c, lang: lang.startswith("zh"),
            preview=previews.append,
            preview_interval_s=0.02,
            preview_min_s=0.5,
        )
        self.assertTrue(session.start())
        import time
        deadline = time.time() + 2.0
        while not previews and time.time() < deadline:
            time.sleep(0.01)
        session.discard()
        self.assertEqual(previews[0], "conv:简体")
        count_after = len(previews)
        time.sleep(0.06)
        self.assertEqual(len(previews), count_after)

    def test_preview_suppressed_after_stop(self):
        import numpy as np
        import threading
        import time

        entered = threading.Event()
        release = threading.Event()
        previews = []

        class PreviewRecorder(FakeRecorder):
            sample_rate = 16000

            def snapshot_audio(self, max_seconds=None):
                return np.full(16000, 0.2, dtype=np.float32)

        class SlowPreviewTranscriber(FakeTranscriber):
            def transcribe_preview(self, audio, cfg):
                entered.set()
                release.wait(5)
                return Transcript("late", "en", "Whisper small")

        session = Session(
            recorder=PreviewRecorder(),
            transcriber=SlowPreviewTranscriber(),
            converter=FakeConverter(),
            deliver=lambda t, m: m,
            settings_getter=lambda: make_cfg(),
            recording_params=lambda c: ("default", 16000),
            preview=previews.append,
            preview_interval_s=0.01,
            preview_min_s=0.5,
        )
        try:
            session.start()
            self.assertTrue(entered.wait(2))
            session.discard()
            release.set()
            time.sleep(0.05)
        finally:
            release.set()
        self.assertEqual(previews, [])

    def test_preview_keeps_updating_past_window_cap(self):
        import numpy as np
        import time

        previews = []

        class RollingRecorder(FakeRecorder):
            sample_rate = 16000

            def __init__(self):
                super().__init__()
                self.total_samples = 192000

            def snapshot_audio(self, max_seconds=None):
                self.total_samples += 16000
                # Always returns the capped 12s window length (192000)
                return np.full(192000, 0.2, dtype=np.float32)

        class CountingTranscriber(FakeTranscriber):
            def __init__(self):
                super().__init__()
                self.n = 0

            def transcribe_preview(self, audio, cfg):
                self.n += 1
                return Transcript("draft %d" % self.n, "en", "Whisper small")

        session = Session(
            recorder=RollingRecorder(),
            transcriber=CountingTranscriber(),
            converter=FakeConverter(),
            deliver=lambda t, m: m,
            settings_getter=lambda: make_cfg(),
            recording_params=lambda c: ("default", 16000),
            preview=previews.append,
            preview_interval_s=0.015,
            preview_min_s=0.5,
        )
        session.start()
        deadline = time.time() + 2.0
        while len(previews) < 3 and time.time() < deadline:
            time.sleep(0.01)
        session.discard()
        self.assertGreaterEqual(len(previews), 3)
        self.assertEqual(previews[:3], ["draft 1", "draft 2", "draft 3"])



if __name__ == "__main__":
    unittest.main()