# Tests for the audio_io module. Pure stdlib + numpy; no audio engine needed
# for resolution/encoding logic.
import os
import sys
import tempfile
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


if __name__ == "__main__":
    unittest.main()