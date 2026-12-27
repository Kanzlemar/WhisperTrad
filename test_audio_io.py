# Tests for the audio_io module. Pure stdlib + numpy; no audio engine needed
# for resolution/encoding logic.
import ctypes
import os
import struct
import sys
import tempfile
import threading
import unittest
from unittest import mock

import numpy as np

import audio_io


def _device(name, hostapi=0, input=1):
    return {"name": name, "hostapi": hostapi, "max_input_channels": input}


def _api(name):
    return {"name": name}


class ResolveDeviceTest(unittest.TestCase):
    def test_none_and_default_mean_system_default(self):
        self.assertIsNone(audio_io.resolve_device(None, [], []))
        self.assertIsNone(audio_io.resolve_device("default", [], []))

    def test_explicit_index_is_kept(self):
        devs = [_device("Mic A"), _device("Mic B")]
        self.assertEqual(audio_io.resolve_device(1, devs, []), 1)

    def test_out_of_range_index_resolves_by_name(self):
        devs = [_device("Realtek"), _device("Other")]
        self.assertEqual(audio_io.resolve_device(5, devs, []), None)

    def test_unique_name_match(self):
        devs = [_device("Microphone (Realtek)"), _device("Webcam")]
        self.assertEqual(audio_io.resolve_device("realtek", devs, []), 0)

    def test_ambiguous_name_prefers_wasapi(self):
        devs = [
            {"name": "Microphone", "hostapi": 0, "max_input_channels": 1},
            {"name": "Microphone", "hostapi": 1, "max_input_channels": 1},
            {"name": "Microphone", "hostapi": 2, "max_input_channels": 1},
        ]
        apis = [_api("MME"), _api("WASAPI"), _api("DirectSound")]
        self.assertEqual(audio_io.resolve_device("microphone", devs, apis), 1)

    def test_ambiguous_name_falls_back_to_first_without_apis(self):
        devs = [
            {"name": "Microphone", "hostapi": 0, "max_input_channels": 1},
            {"name": "Microphone", "hostapi": 1, "max_input_channels": 1},
        ]
        self.assertEqual(audio_io.resolve_device("microphone", devs, []), 0)

    def test_no_match_returns_none(self):
        devs = [_device("Webcam")]
        self.assertIsNone(audio_io.resolve_device("bluetooth", devs, []))

    def test_output_only_devices_are_not_candidates(self):
        devs = [{"name": "Speakers", "hostapi": 0, "max_input_channels": 0}]
        self.assertIsNone(audio_io.resolve_device("speakers", devs, []))


class ListDevicesShapeTest(unittest.TestCase):
    def test_entries_have_index_and_name(self):
        # sounddevice presence varies by env; only the shape is pinned.
        for d in audio_io.list_input_devices():
            self.assertIn("index", d)
            self.assertIn("name", d)
            self.assertIsInstance(d["name"], str)


class ResamplerTest(unittest.TestCase):
    """Seam A: the streaming 48k->16k resampler behind native-rate capture."""

    @staticmethod
    def _sine(freq, rate, seconds, amp=1.0):
        n = int(seconds * rate)
        t = np.arange(n, dtype=np.float64) / rate
        return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)

    def test_resampling_is_identical_across_any_chunking(self):
        # The core streaming contract: chunk boundaries must never matter.
        x = self._sine(1000, 48000, 1.0)
        for size in (7000, 1234, 321, 48000):
            with self.subTest(chunk_size=size):
                whole_r = audio_io.Resampler(48000, 16000)
                whole = np.concatenate([whole_r.process(x), whole_r.flush()])
                chunked = audio_io.Resampler(48000, 16000)
                parts = [chunked.process(x[i:i + size])
                         for i in range(0, len(x), size)]
                out = np.concatenate(parts + [chunked.flush()])
                self.assertEqual(out.tolist(), whole.tolist())
                self.assertAlmostEqual(len(whole), len(x) / 3, delta=2)

    def test_dc_passes_at_unity_gain(self):
        out = audio_io.Resampler(48000, 16000).process(
            np.full(48000, 1.0, dtype=np.float32))
        self.assertAlmostEqual(float(out.mean()), 1.0, delta=1e-2)

    def test_passband_tone_preserved(self):
        rate, freq, amp = 48000, 1000, 0.8
        x = self._sine(freq, rate, 1.0, amp=amp)
        out = audio_io.Resampler(rate, 16000).process(x).astype(np.float64)
        rms = float(np.sqrt(np.mean(out[200:-200] ** 2)))
        self.assertAlmostEqual(rms, amp / np.sqrt(2), delta=amp * 0.06)

    def test_out_of_band_tone_attenuated(self):
        rate, freq = 48000, 22000  # above the 8k output Nyquist
        x = self._sine(freq, rate, 1.0)
        out = audio_io.Resampler(rate, 16000).process(x).astype(np.float64)
        rms = float(np.sqrt(np.mean(out ** 2)))
        self.assertLess(rms, 0.014)  # >34 dB down from the 0.707 input RMS

    def test_upsample_preserves_tone_and_length(self):
        rate, freq, amp = 8000, 1000, 0.8
        x = self._sine(freq, rate, 1.0, amp=amp)
        r = audio_io.Resampler(rate, 16000)
        out = np.concatenate([r.process(x), r.flush()]).astype(np.float64)
        rms = float(np.sqrt(np.mean(out[200:-200] ** 2)))
        self.assertAlmostEqual(rms, amp / np.sqrt(2), delta=amp * 0.06)
        self.assertAlmostEqual(len(out), len(x) * 2, delta=4)


class RecorderNativeRateFallbackTest(unittest.TestCase):
    """Seam B: a device that refuses 16 kHz is still used — at its native
    rate, resampled down — instead of silently switching to another mic."""

    def _fake_sd(self, fails=((0, 16000),)):
        if "sounddevice" in sys.modules:
            del sys.modules["sounddevice"]
        fake_sd = mock.Mock()
        fake_sd.query_devices.return_value = [
            {"name": "Mic", "hostapi": 0, "max_input_channels": 1,
             "default_samplerate": 48000}]
        fake_sd.query_hostapis.return_value = []
        stream = mock.Mock()

        def _input(**kwargs):
            if (kwargs.get("device"), kwargs.get("samplerate")) in fails:
                raise Exception("open failed for %s" % kwargs)
            return stream

        fake_sd.InputStream.side_effect = _input
        sys.modules["sounddevice"] = fake_sd
        return fake_sd, stream

    def test_configured_mic_reopens_at_native_rate_and_resamples(self):
        with mock.patch.dict(sys.modules):
            fake_sd, _ = self._fake_sd(fails=((0, 16000),))
            logs = []
            r = audio_io.Recorder(sample_rate=16000, device="Mic",
                                  log=logs.append)
            r.start()
            calls = fake_sd.InputStream.call_args_list
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0].kwargs["device"], 0)
            self.assertEqual(calls[0].kwargs["samplerate"], 16000)
            self.assertEqual(calls[1].kwargs["device"], 0)  # same mic, not default
            self.assertEqual(calls[1].kwargs["samplerate"], 48000)
            cb = calls[1].kwargs["callback"]
            cb(np.full((480, 1), 1.0, dtype=np.float32), 480, None, None)
            r.stop()
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "out.wav")
                self.assertTrue(r.save_wav(p))
                with open(p, "rb") as f:
                    hdr = f.read(44)
                    self.assertEqual(hdr[24:28], b"\x80\x3e\x00\x00")  # 16000 Hz
                    n_bytes = struct.unpack("<I", hdr[40:44])[0]
                    self.assertAlmostEqual(n_bytes // 2, 160, delta=2)
                    data = np.frombuffer(f.read(), dtype=np.int16)
                    self.assertAlmostEqual(float(data.mean() / 32767.0),
                                           1.0, delta=2e-2)
            self.assertTrue(any("resampl" in m for m in logs))

    def test_default_fallback_only_when_native_rate_also_fails(self):
        with mock.patch.dict(sys.modules):
            fake_sd, _ = self._fake_sd(fails=((0, 16000), (0, 48000)))
            logs = []
            r = audio_io.Recorder(sample_rate=16000, device="Mic",
                                  log=logs.append)
            r.start()
            calls = fake_sd.InputStream.call_args_list
            self.assertEqual(len(calls), 3)
            self.assertEqual(calls[1].kwargs["device"], 0)  # tried native first
            self.assertIsNone(calls[2].kwargs["device"])    # then default
            self.assertEqual(calls[2].kwargs["samplerate"], 16000)
            self.assertTrue(any("default" in m for m in logs))
            cb = calls[2].kwargs["callback"]
            cb(np.full((32, 1), 0.5, dtype=np.float32), 32, None, None)
            r.stop()
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "out.wav")
                self.assertTrue(r.save_wav(p))
                with open(p, "rb") as f:
                    hdr = f.read(44)
                    self.assertEqual(hdr[24:28], b"\x80\x3e\x00\x00")  # 16000 Hz

    def test_direct_path_snapshots_input_buffer(self):
        # sounddevice recycles the input buffer across callback blocks; the
        # recorder must snapshot each block, not keep an aliasing view.
        with mock.patch.dict(sys.modules):
            fake_sd, _ = self._fake_sd(fails=())
            r = audio_io.Recorder(sample_rate=16000, device="Mic")
            r.start()
            cb = fake_sd.InputStream.call_args_list[0].kwargs["callback"]
            buf = np.full((16, 1), 0.25, dtype=np.float32)
            cb(buf, 16, None, None)
            buf.fill(0.9)  # later block overwrites the recycled buffer
            r.stop()
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "out.wav")
                self.assertTrue(r.save_wav(p))
                with open(p, "rb") as f:
                    f.read(44)
                    data = np.frombuffer(f.read(), dtype=np.int16) / 32767.0
            self.assertGreater(float(data.max()), 0.24)  # snapshot survives
            self.assertLess(float(data.max()), 0.85)     # not the overwritten value

    def test_default_device_still_raises_when_16k_fails(self):
        with mock.patch.dict(sys.modules):
            self._fake_sd(fails=((None, 16000),))
            r = audio_io.Recorder(sample_rate=16000, device="default")
            with self.assertRaises(Exception):
                r.start()


class OpenCaptureTest(unittest.TestCase):
    """Seam C: the open/fallback/resample ladder as one capability.

    Dictation (Recorder) and the GUI mic test both open through open_capture,
    so the native-rate fallback policy lives in exactly one place.
    """

    def _fake_sd(self, fails=((0, 16000),)):
        if "sounddevice" in sys.modules:
            del sys.modules["sounddevice"]
        fake_sd = mock.Mock()
        fake_sd.query_devices.return_value = [
            {"name": "Mic", "hostapi": 0, "max_input_channels": 1,
             "default_samplerate": 48000}]
        fake_sd.query_hostapis.return_value = []
        stream = mock.Mock()

        def _input(**kwargs):
            if (kwargs.get("device"), kwargs.get("samplerate")) in fails:
                raise Exception("open failed for %s" % kwargs)
            return stream

        fake_sd.InputStream.side_effect = _input
        sys.modules["sounddevice"] = fake_sd
        return fake_sd, stream

    def test_opens_at_requested_rate_without_fallback(self):
        with mock.patch.dict(sys.modules):
            fake_sd, _ = self._fake_sd(fails=())
            stream, opened = audio_io.open_capture("Mic", 16000)
            self.assertEqual(opened, 16000)
            kwargs = fake_sd.InputStream.call_args.kwargs
            self.assertEqual(kwargs["device"], 0)
            self.assertEqual(kwargs["samplerate"], 16000)

    def test_native_rate_fallback_returns_native_rate(self):
        with mock.patch.dict(sys.modules):
            fake_sd, _ = self._fake_sd(fails=((0, 16000),))
            stream, opened = audio_io.open_capture("Mic", 16000)
            calls = fake_sd.InputStream.call_args_list
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0].kwargs["samplerate"], 16000)
            self.assertEqual(calls[1].kwargs["device"], 0)  # same mic, not default
            self.assertEqual(calls[1].kwargs["samplerate"], 48000)
            self.assertEqual(opened, 48000)

    def test_default_device_fallback_when_native_also_fails(self):
        with mock.patch.dict(sys.modules):
            fake_sd, _ = self._fake_sd(fails=((0, 16000), (0, 48000)))
            logs = []
            stream, opened = audio_io.open_capture("Mic", 16000, log=logs.append)
            calls = fake_sd.InputStream.call_args_list
            self.assertEqual(len(calls), 3)
            self.assertEqual(calls[1].kwargs["device"], 0)   # native tried first
            self.assertIsNone(calls[2].kwargs["device"])     # then the default
            self.assertEqual(calls[2].kwargs["samplerate"], 16000)
            self.assertEqual(opened, 16000)
            self.assertTrue(any("default" in m for m in logs))

    def test_default_device_raises_when_requested_rate_fails(self):
        with mock.patch.dict(sys.modules):
            self._fake_sd(fails=((None, 16000),))
            with self.assertRaises(Exception):
                audio_io.open_capture("default", 16000)

    def test_no_native_attempt_when_device_is_default(self):
        """A default-device open never consults a native rate."""
        with mock.patch.dict(sys.modules):
            fake_sd, _ = self._fake_sd(fails=((None, 16000),))
            with self.assertRaises(Exception):
                audio_io.open_capture("default", 16000)
            self.assertEqual(len(fake_sd.InputStream.call_args_list), 1)

    def test_default_device_passes_none_index_to_open_stream(self):
        with mock.patch.dict(sys.modules):
            fake_sd, _ = self._fake_sd(fails=())
            stream, opened = audio_io.open_capture("default", 16000)
            self.assertIsNone(fake_sd.InputStream.call_args.kwargs["device"])
            self.assertEqual(opened, 16000)

    def test_injected_open_stream_skips_sounddevice_input(self):
        """The seam takes an injectable open_stream; only device knowledge
        comes from sounddevice."""
        if "sounddevice" in sys.modules:
            del sys.modules["sounddevice"]
        fake_sd = mock.Mock()
        fake_sd.query_devices.return_value = [
            {"name": "Mic", "hostapi": 0, "max_input_channels": 1,
             "default_samplerate": 48000}]
        fake_sd.query_hostapis.return_value = []
        with mock.patch.dict(sys.modules):
            sys.modules["sounddevice"] = fake_sd
            calls = []
            stream = object()

            def fake_open(index, rate):
                calls.append((index, rate))
                return stream

            got, opened = audio_io.open_capture("Mic", 16000, open_stream=fake_open)
            self.assertIs(got, stream)
            self.assertEqual(opened, 16000)
            self.assertEqual(calls, [(0, 16000)])


class SaveWavTest(unittest.TestCase):
    def test_save_wav_defaults_to_false_with_no_audio(self):
        r = audio_io.Recorder()
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(r.save_wav(os.path.join(d, "out.wav")))

    def test_save_wav_writes_16k_mono_wav(self):
        r = audio_io.Recorder(sample_rate=16000)
        r._chunks = [np.array([0.5, -0.5, 0.25], dtype=np.float32)]
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "out.wav")
            self.assertTrue(r.save_wav(p))
            with open(p, "rb") as f:
                self.assertEqual(f.read(44)[24:28], b"\x80\x3e\x00\x00")  # sample rate 16000


class GetAudioTest(unittest.TestCase):
    def test_get_audio_returns_empty_array_when_no_audio(self):
        r = audio_io.Recorder()
        audio = r.get_audio()
        self.assertIsInstance(audio, np.ndarray)
        self.assertEqual(len(audio), 0)

    def test_get_audio_returns_concatenated_float32_array_clipped(self):
        r = audio_io.Recorder()
        c1 = np.array([0.1, 1.5], dtype=np.float32)
        c2 = np.array([-2.0, 0.4], dtype=np.float32)
        r._chunks = [c1, c2]
        audio = r.get_audio()
        self.assertIsInstance(audio, np.ndarray)
        self.assertEqual(audio.dtype, np.float32)
        np.testing.assert_allclose(audio, [0.1, 1.0, -1.0, 0.4], atol=1e-5)

    def test_snapshot_audio_is_non_destructive_and_supports_window(self):
        r = audio_io.Recorder(sample_rate=4)
        r._chunks = [
            np.array([0.1, 0.2, 0.3], dtype=np.float32),
            np.array([0.4, 1.5, -0.5], dtype=np.float32),
        ]
        snap = r.snapshot_audio(max_seconds=1.0)
        np.testing.assert_allclose(snap, [0.3, 0.4, 1.0, -0.5], atol=1e-5)
        # original chunks are preserved untouched for the final pass
        self.assertEqual(len(r.get_audio()), 6)

    def test_update_level_tracks_rms_and_resets_on_stop(self):
        r = audio_io.Recorder()
        self.assertEqual(r.level, 0.0)
        r._update_level(np.full(160, 0.1, dtype=np.float32))
        self.assertGreater(r.level, 0.3)
        r.stop()
        self.assertEqual(r.level, 0.0)


class RecorderStartContractTest(unittest.TestCase):
    def _fake_sd(self):
        if "sounddevice" in sys.modules:
            del sys.modules["sounddevice"]
        fake_sd = mock.Mock()
        fake_sd.InputStream.return_value = mock.Mock()
        sys.modules["sounddevice"] = fake_sd
        return fake_sd

    def test_start_accepts_per_call_device_and_sample_rate(self):
        # The session seam is recorder.start(device=, sample_rate=) — pin that
        # the real Recorder honours per-call overrides (issue 05).
        with mock.patch.dict(sys.modules):
            fake_sd = self._fake_sd()
            fake_sd.query_devices.return_value = [
                {"name": "Microphone", "hostapi": 0, "max_input_channels": 1}]
            fake_sd.query_hostapis.return_value = []
            r = audio_io.Recorder()
            r.start(device="Mic", sample_rate=44100)
            _, kwargs = fake_sd.InputStream.call_args
            self.assertEqual(kwargs["device"], 0)  # resolved to the Mic index
            self.assertEqual(kwargs["samplerate"], 44100)
            self.assertEqual(r.device, "Mic")
            self.assertEqual(r.sample_rate, 44100)

    def test_start_falls_back_to_constructor_defaults(self):
        with mock.patch.dict(sys.modules):
            fake_sd = self._fake_sd()
            r = audio_io.Recorder(sample_rate=16000, device="default")
            r.start()
            _, kwargs = fake_sd.InputStream.call_args
            self.assertIsNone(kwargs["device"])  # "default" -> system default
            self.assertEqual(kwargs["samplerate"], 16000)


class RecorderStartFailureTest(unittest.TestCase):
    """A stream that opens but refuses to start must not wedge the recorder.

    The ladder only vets ``open``; ``Pa_StartStream`` can still fail on a stale
    WASAPI handle (AUDCLNT_E_UNSUPPORTED_FORMAT after the device churned
    underneath a long-running process). Leaving that stream assigned leaks a
    client per press, and keeping the learned index/rate makes every later
    press retry the same broken path until the app is restarted.
    """

    MIC = {"name": "Mic", "hostapi": 0, "max_input_channels": 1,
           "default_samplerate": 48000}

    def _fake_sd(self, start_error):
        if "sounddevice" in sys.modules:
            del sys.modules["sounddevice"]
        fake_sd = mock.Mock()
        fake_sd.query_devices.return_value = [dict(self.MIC)]
        fake_sd.query_hostapis.return_value = []
        opened = []

        def _input(**kwargs):
            if kwargs.get("samplerate") == 16000:
                raise Exception("Invalid sample rate")   # the C270 case
            stream = mock.Mock()
            opened.append(stream)
            if start_error is not None and len(opened) == 2:
                stream.start.side_effect = start_error
            return stream

        fake_sd.InputStream.side_effect = _input
        sys.modules["sounddevice"] = fake_sd
        return fake_sd, opened

    def test_failed_start_closes_the_stream_and_forgets_the_learned_path(self):
        with mock.patch.dict(sys.modules):
            fake_sd, opened = self._fake_sd(
                Exception("Error starting stream: Unanticipated host error "
                          "AUDCLNT_E_UNSUPPORTED_FORMAT"))
            r = audio_io.Recorder(sample_rate=16000, device="Mic")
            r.start()                                   # learns 48000
            self.assertIn(("Mic", 16000), r._rate_cache)
            r.stop()

            with self.assertRaises(Exception):
                r.start()                               # the wedged press

            self.assertIsNone(r._stream)                # no half-open stream
            self.assertTrue(opened[1].close.called)     # and it was released
            self.assertNotIn(("Mic", 16000), r._rate_cache)

            # the next press must re-enumerate instead of replaying the
            # poisoned index/rate straight from the cache
            queries = fake_sd.query_devices.call_count
            r.start()
            self.assertGreater(fake_sd.query_devices.call_count, queries)
            r.stop()


class ThreadApartmentTest(unittest.TestCase):
    """A dictation opens on a fresh worker thread on every press (ADR-0007).

    PortAudio's WASAPI backend will not start a stream on a thread without a
    COM apartment: measured on the C270, 0 of 6 starts succeed without one and
    6 of 6 with one (the failure surfaces as AUDCLNT_E_UNSUPPORTED_FORMAT).
    Python threads start with none, so the capture seam has to establish it —
    for the thread doing the opening, not once for the process.
    """

    def _run_on_new_thread(self, fn):
        out = []
        t = threading.Thread(target=lambda: out.append(fn()))
        t.start()
        t.join()
        return out[0]

    def test_establishes_the_apartment_once_per_thread(self):
        calls = []

        def fake_co_initialize(unk, flags):
            calls.append(threading.get_ident())
            return 0   # S_OK

        with mock.patch.object(ctypes.windll.ole32, "CoInitializeEx",
                               side_effect=fake_co_initialize):
            def body():
                return (audio_io.ensure_com_initialized(),
                        audio_io.ensure_com_initialized())

            self.assertEqual(self._run_on_new_thread(body), (True, True))
            self.assertEqual(len(calls), 1)   # the second call reused it

            self._run_on_new_thread(body)
            self.assertEqual(len(calls), 2)   # a new thread needs its own

    def test_recorder_start_initialises_the_apartment_on_its_thread(self):
        fake_sd = mock.Mock()
        fake_sd.query_devices.return_value = [
            {"name": "Mic", "hostapi": 0, "max_input_channels": 1}]
        fake_sd.query_hostapis.return_value = []
        seen = []
        real = audio_io.ensure_com_initialized

        def spy():
            seen.append(threading.get_ident())
            return real()

        with mock.patch.dict(sys.modules), \
                mock.patch.object(audio_io, "ensure_com_initialized", spy):
            sys.modules["sounddevice"] = fake_sd
            r = audio_io.Recorder(sample_rate=16000, device="Mic")

            def body():
                r.start()
                return threading.get_ident()

            opener = self._run_on_new_thread(body)
            r.stop()
        self.assertEqual(seen[0], opener)   # initialised on the opening thread


class DiagnoseOpenTimesTest(unittest.TestCase):
    """Ticket 01: the one-shot tray diagnostic must cover every host API.

    Dictation only ever opens the WASAPI variant, so the diagnostic answers a
    different question: does *any* host API open this mic quickly after idle?
    """

    DEVICES = [
        {"name": "Mic (Webcam)", "hostapi": 0, "max_input_channels": 1,
         "default_samplerate": 48000},
        {"name": "Speakers", "hostapi": 0, "max_input_channels": 0,
         "default_samplerate": 48000},
        {"name": "Mic (Webcam)", "hostapi": 1, "max_input_channels": 1,
         "default_samplerate": 44100},
    ]
    APIS = [{"name": "MME"}, {"name": "Windows WASAPI"}]

    def _run(self, open_stream):
        return audio_io.diagnose_open_times(
            "Mic", 16000,
            query_devices=lambda: self.DEVICES,
            query_hostapis=lambda: self.APIS,
            open_stream=open_stream)

    def test_covers_every_matching_entry_and_names_the_host_api(self):
        seen = []

        def open_stream(index, rate):
            seen.append((index, rate))
            return mock.Mock()

        _, rows = self._run(open_stream)
        self.assertEqual(seen, [(0, 48000), (2, 44100)])
        self.assertEqual([r["hostapi"] for r in rows], ["MME",
                                                        "Windows WASAPI"])
        self.assertEqual([r["rate"] for r in rows], [48000, 44100])

    def test_records_open_cost_per_entry(self):
        def open_stream(index, rate):
            if index == 0:
                import time
                time.sleep(0.05)
            return mock.Mock()

        _, rows = self._run(open_stream)
        self.assertGreaterEqual(rows[0]["ms"], 40.0)
        self.assertLess(rows[1]["ms"], 40.0)

    def test_failed_open_is_reported_not_raised(self):
        def open_stream(index, rate):
            raise Exception("invalid rate")

        _, rows = self._run(open_stream)
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertIn("invalid rate", row["error"])
            self.assertIsNotNone(row["ms"])

    def test_output_only_devices_are_skipped(self):
        _, rows = self._run(lambda index, rate: mock.Mock())
        self.assertNotIn(1, [r["index"] for r in rows])

    def test_format_names_the_fastest_entry(self):
        _, rows = self._run(lambda index, rate: mock.Mock())
        text = audio_io.format_diagnosis(12.3, rows)
        self.assertIn("enum=", text)
        self.assertIn("WASAPI", text)


class LearnedDeviceRateTest(unittest.TestCase):
    """Ticket 02 / ADR-0006: pay the ladder once per device, then open once."""

    def _fake_sd(self, fails=((0, 16000),)):
        if "sounddevice" in sys.modules:
            del sys.modules["sounddevice"]
        fake_sd = mock.Mock()
        fake_sd.query_devices.return_value = [
            {"name": "Mic", "hostapi": 0, "max_input_channels": 1,
             "default_samplerate": 48000}]
        fake_sd.query_hostapis.return_value = []
        stream = mock.Mock()

        def _input(**kwargs):
            if (kwargs.get("device"), kwargs.get("samplerate")) in fails:
                raise Exception("open failed for %s" % kwargs)
            return stream

        fake_sd.InputStream.side_effect = _input
        sys.modules["sounddevice"] = fake_sd
        return fake_sd, stream

    def test_second_open_uses_the_learned_rate_in_one_call(self):
        with mock.patch.dict(sys.modules):
            fake_sd, _ = self._fake_sd()
            cache = {}
            audio_io.open_capture("Mic", 16000, cache=cache)
            self.assertEqual(len(fake_sd.InputStream.call_args_list), 2)
            fake_sd.InputStream.reset_mock()
            _, opened = audio_io.open_capture("Mic", 16000, cache=cache)
            calls = fake_sd.InputStream.call_args_list
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0].kwargs["samplerate"], 48000)
            self.assertEqual(opened, 48000)

    def test_learned_open_never_reenumerates_the_devices(self):
        with mock.patch.dict(sys.modules):
            fake_sd, _ = self._fake_sd()
            cache = {}
            audio_io.open_capture("Mic", 16000, cache=cache)
            fake_sd.query_devices.reset_mock()
            fake_sd.query_hostapis.reset_mock()
            audio_io.open_capture("Mic", 16000, cache=cache)
            self.assertEqual(fake_sd.query_devices.call_count, 0)
            self.assertEqual(fake_sd.query_hostapis.call_count, 0)

    def test_stale_learned_rate_falls_back_to_the_ladder(self):
        with mock.patch.dict(sys.modules):
            fake_sd, _ = self._fake_sd(fails=((0, 16000), (0, 96000)))
            cache = {("Mic", 16000): {"index": 0, "rate": 96000}}
            _, opened = audio_io.open_capture("Mic", 16000, cache=cache)
            self.assertEqual(opened, 48000)
            self.assertEqual(cache[("Mic", 16000)]["rate"], 48000)

    def test_default_device_is_never_cached(self):
        with mock.patch.dict(sys.modules):
            self._fake_sd(fails=())
            cache = {}
            audio_io.open_capture("default", 16000, cache=cache)
            self.assertEqual(cache, {})


if __name__ == "__main__":
    unittest.main()