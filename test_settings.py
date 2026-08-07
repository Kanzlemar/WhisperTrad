# Tests for the WhisperTrad settings module. Pure unittest, no runtime deps.
import copy
import io
import json
import os
import tempfile
import unittest

from settings import (
    DEFAULTS,
    get_settings,
    hotkey_match,
    load_settings,
    model_params,
    recording_params,
    save_settings,
    settings_path,
    should_convert,
)


class SettingsDefaultsTest(unittest.TestCase):
    def test_absent_file_yields_defaults(self):
        """An absent file must load defaults exactly mirroring today's hardcodes."""
        with tempfile.TemporaryDirectory() as d:
            cfg = load_settings(os.path.join(d, "nope.json"))
        self.assertEqual(cfg["recording"]["device"], "default")
        self.assertEqual(cfg["recording"]["sample_rate"], 16000)
        self.assertEqual(cfg["hotkey"]["ctrl"], True)
        self.assertEqual(cfg["hotkey"]["alt"], False)
        self.assertEqual(cfg["hotkey"]["win"], True)
        self.assertEqual(cfg["language"], "auto")
        self.assertEqual(cfg["convert_to_traditional"], True)
        self.assertEqual(cfg["model"]["size"], "small")
        self.assertEqual(cfg["model"]["device"], "cuda")
        self.assertEqual(cfg["model"]["compute_type"], "float16")

    def test_empty_file_returns_defaults(self):
        """An empty JSON file must produce the defaults, not crash."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write("{}")
            cfg = load_settings(p)
        self.assertEqual(cfg["language"], "auto")
        self.assertEqual(cfg["convert_to_traditional"], True)

    def test_corrupt_file_returns_defaults_and_does_not_raise(self):
        """A non-JSON file must fall back to defaults rather than crash."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write("{not json!!")
            cfg = load_settings(p)
        self.assertEqual(cfg["model"]["size"], "small")

    def test_invalid_model_size_falls_back(self):
        """An invalid enum value for model size must silently fall back."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"model": {"size": "enormous"}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["model"]["size"], "small")

    def test_invalid_model_backend_falls_back(self):
        """An unknown model backend must silently fall back to whisper."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"model": {"backend": "magic"}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["model"]["backend"], "whisper")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"model": {"backend": "funasr"}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["model"]["backend"], "funasr")

    def test_invalid_sample_rate_falls_back(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"recording": {"sample_rate": "fast"}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["recording"]["sample_rate"], 16000)


class SettingsRoundTripTest(unittest.TestCase):
    def test_save_then_load_round_trips(self):
        """Saving settings to a file then loading them must yield identical values."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            original = copy.deepcopy(DEFAULTS)
            original["language"] = "zh-CN"
            original["convert_to_traditional"] = False
            original["model"]["size"] = "medium"
            original["hotkey"]["win"] = False
            original["hotkey"]["alt"] = True
            original["hotkey"]["vk"] = 0x12
            original["recording"]["device"] = "Microphone (Realtek)"
            save_settings(p, original)
            cfg = load_settings(p)
        self.assertEqual(cfg["language"], "zh-CN")
        self.assertEqual(cfg["convert_to_traditional"], False)
        self.assertEqual(cfg["model"]["size"], "medium")
        self.assertEqual(cfg["hotkey"]["win"], False)
        self.assertEqual(cfg["hotkey"]["alt"], True)
        self.assertEqual(cfg["hotkey"]["vk"], 0x12)
        self.assertEqual(cfg["recording"]["device"], "Microphone (Realtek)")

    def test_partial_file_is_merged_over_defaults(self):
        """A file with only one key set keeps the other defaults."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"language": "yue"}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["language"], "yue")
        self.assertEqual(cfg["convert_to_traditional"], True)
        self.assertEqual(cfg["model"]["size"], "small")


class RoutingHelpersTest(unittest.TestCase):
    def test_should_convert_default_true_for_chinese(self):
        """With conversion on and Chinese language, text routes through converter."""
        cfg = copy.deepcopy(DEFAULTS)
        self.assertTrue(should_convert(cfg, "zh"))

    def test_should_convert_false_when_toggle_off(self):
        cfg = copy.deepcopy(DEFAULTS)
        cfg["convert_to_traditional"] = False
        self.assertFalse(should_convert(cfg, "zh"))

    def test_should_convert_false_for_english_override(self):
        """Forcing English must skip conversion even if the toggle is on."""
        cfg = copy.deepcopy(DEFAULTS)
        cfg["language"] = "en"
        cfg["convert_to_traditional"] = True
        self.assertFalse(should_convert(cfg, "en"))

    def test_should_convert_true_for_explicit_cantonese_override(self):
        cfg = copy.deepcopy(DEFAULTS)
        cfg["language"] = "yue"
        self.assertTrue(should_convert(cfg, "yue"))

    def test_model_params_pass_through(self):
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["size"] = "medium"
        cfg["model"]["device"] = "cuda"
        self.assertEqual(model_params(cfg), ("medium", "cuda", "float16"))

    def test_model_params_cpu_derives_int8(self):
        """CPU must derive an int8 compute type, never float16."""
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["device"] = "cpu"
        cfg["model"]["compute_type"] = "float16"  # stale value, should be overridden
        self.assertEqual(model_params(cfg), ("small", "cpu", "int8"))

    def test_recording_params_pass_through(self):
        cfg = copy.deepcopy(DEFAULTS)
        cfg["recording"]["device"] = "Mic"
        cfg["recording"]["sample_rate"] = 44100
        self.assertEqual(recording_params(cfg), ("Mic", 44100))

    def test_hotkey_match_requires_all_pressed_modifiers(self):
        """Hotkey fires only when every configured modifier is held."""
        cfg = copy.deepcopy(DEFAULTS)  # ctrl+win, vk=91 (win key)
        pressed = {"ctrl": True, "alt": False, "shift": False, "win": True}
        self.assertTrue(hotkey_match(cfg["hotkey"], pressed, 91))
        self.assertFalse(hotkey_match(cfg["hotkey"], {"ctrl": True, "alt": False,
                                                      "shift": False, "win": False}, 91))

    def test_hotkey_match_respects_base_vk(self):
        cfg = copy.deepcopy(DEFAULTS)
        pressed = {"ctrl": True, "alt": False, "shift": False, "win": True}
        self.assertFalse(hotkey_match(cfg["hotkey"], pressed, 0x41))  # some other key

    def test_hotkey_match_extra_pressed_modifier_blocks_fire(self):
        """An unconfigured modifier being held should not trigger."""
        cfg = copy.deepcopy(DEFAULTS)
        cfg["hotkey"]["alt"] = False
        pressed = {"ctrl": True, "alt": True, "shift": False, "win": True}
        self.assertFalse(hotkey_match(cfg["hotkey"], pressed, 91))


class SettingsPathTest(unittest.TestCase):
    def test_path_is_namespaced_flag(self):
        """settings_path uses a 'flag' to name the file under a directory."""
        self.assertEqual(
            settings_path("C:/x", "myflag"), os.path.join("C:/x", "myflag.json"))