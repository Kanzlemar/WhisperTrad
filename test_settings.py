# Tests for the WhisperTrad settings module. Pure unittest, no runtime deps.
import copy
import io
import json
import os
import tempfile
import threading
import unittest

import model_resolution as mr
from settings import (
    DEFAULT_PRESET,
    DEFAULTS,
    delivery_mode,
    get_settings,
    hotkey_match,
    load_settings,
    model_params,
    onboarding_completed,
    recording_params,
    save_settings,
    settings_path,
    should_convert,
    ui_accent,
    ui_theme,
    validated_settings,
)

PRESETS = mr.PRESETS
PRESET_OPTIONS = mr.PRESET_OPTIONS
bundled_preset_options = mr.bundled_preset_options
backend_label = mr.backend_label
engine_fallback_source = mr.engine_fallback_source
has_local_model = mr.has_local_model
preset_options_for = mr.preset_options_for
preset_params = mr.preset_params
preset_for_source = mr.preset_for_source
resolve_whisper_source = mr.resolve_whisper_source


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
        self.assertEqual(cfg["delivery_mode"], "paste")
        self.assertEqual(cfg["model"]["size"], "small")
        self.assertEqual(cfg["model"]["device"], "cuda")
        self.assertEqual(cfg["model"]["compute_type"], "auto")
        self.assertEqual(cfg["model"]["preset"], DEFAULT_PRESET)

    def test_default_preset_is_sensevoice(self):
        """No bundled models: the fresh-install default is sensevoice, the
        smallest catalog model covering zh/yue/en/ja/ko, installable in-app."""
        self.assertEqual(DEFAULT_PRESET, "sensevoice")

    def test_has_local_model_false_before_any_install(self):
        """A fresh config has no usable checkpoint — the state that makes the
        warmup notice point at 模型管理 instead of a preload failure."""
        with tempfile.TemporaryDirectory() as d:
            cfg = load_settings(os.path.join(d, "nope.json"))
        self.assertFalse(has_local_model(cfg))

    def test_has_local_model_true_for_downloaded_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            model_dir = os.path.join(d, "sensevoice")
            os.makedirs(model_dir)
            cfg = copy.deepcopy(DEFAULTS)
            cfg["model"]["installed"] = [{
                "id": "sensevoice", "engine": "funasr",
                "repo": "FunAudioLLM/SenseVoiceSmall", "source_dir": model_dir,
                "languages": ["zh"], "size_bytes": 1, "builtin": False,
                "label": "SenseVoiceSmall"}]
            self.assertTrue(has_local_model(cfg))

    def test_has_local_model_auto_needs_a_local_checkpoint(self):
        """`auto` warms SenseVoice first; with no local snapshot the frozen
        app cannot serve it, so it must not claim a local model exists."""
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["preset"] = "auto"
        self.assertFalse(has_local_model(cfg))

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

    def test_invalid_delivery_mode_falls_back(self):
        """An invalid delivery_mode must silently fall back to paste."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"delivery_mode": "drag"}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["delivery_mode"], "paste")

    def test_delivery_mode_type_round_trips(self):
        """A type delivery_mode must load and be reported unchanged."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"delivery_mode": "type"}, f)
            cfg = load_settings(p)
        self.assertEqual(delivery_mode(cfg), "type")

    def test_legacy_backend_whisper_migrates_to_preset(self):
        """A legacy backend=whisper file with no preset must map to whisper-small."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"model": {"backend": "whisper"}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["model"]["preset"], "whisper-small")
        self.assertEqual(cfg["model"]["backend"], "whisper")

    def test_legacy_backend_funasr_migrates_to_preset(self):
        """A legacy backend=funasr file with no preset must map to sensevoice."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"model": {"backend": "funasr"}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["model"]["preset"], "sensevoice")
        self.assertEqual(cfg["model"]["backend"], "funasr")

    def test_legacy_backend_auto_migrates_to_preset(self):
        """A legacy backend=auto file with no preset must keep auto semantics."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"model": {"backend": "auto"}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["model"]["preset"], "auto")
        self.assertEqual(cfg["model"]["backend"], "auto")

    def test_invalid_model_backend_without_preset_falls_back(self):
        """An unknown backend and no preset must collapse to the default preset."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"model": {"backend": "magic"}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["model"]["preset"], DEFAULT_PRESET)

    def test_invalid_model_preset_falls_back(self):
        """An unknown preset must silently fall back to the default preset."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"model": {"preset": "magic"}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["model"]["preset"], DEFAULT_PRESET)

    def test_invalid_sample_rate_falls_back(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"recording": {"sample_rate": "fast"}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["recording"]["sample_rate"], 16000)

    def test_no_converter_key_in_defaults_or_loaded_cfg(self):
        """The converter subprocess key is gone from the schema entirely."""
        self.assertNotIn("converter", DEFAULTS)
        with tempfile.TemporaryDirectory() as d:
            cfg = load_settings(os.path.join(d, "nope.json"))
        self.assertNotIn("converter", cfg)

    def test_old_converter_key_in_file_is_ignored(self):
        """A legacy settings.json carrying converter is dropped on load."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"converter": {"python_exe": "x", "script": "y"}}, f)
            cfg = load_settings(p)
        self.assertNotIn("converter", cfg)

    def test_stale_unknown_top_level_keys_are_dropped_on_load(self):
        """A legacy key like output_mode must not survive validation forever."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"output_mode": "type", "language": "yue"}, f)
            cfg = load_settings(p)
        self.assertNotIn("output_mode", cfg)
        self.assertEqual(cfg["language"], "yue")


class ValidatedSettingsTest(unittest.TestCase):
    def test_validated_settings_normalizes_like_a_file_load(self):
        """The store's in-memory validation must match load_settings semantics."""
        with tempfile.TemporaryDirectory() as d:
            cfg = validated_settings({"output_mode": "type",
                                      "model": {"size": "enormous"},
                                      "delivery_mode": "type"})
        self.assertNotIn("output_mode", cfg)
        self.assertEqual(cfg["model"]["size"], "small")
        self.assertEqual(cfg["delivery_mode"], "type")

    def test_validated_settings_keeps_known_sections(self):
        cfg = validated_settings({"language": "zh-CN",
                                  "hotkey": {"vk": 0x12}})
        self.assertEqual(cfg["language"], "zh-CN")
        self.assertEqual(cfg["hotkey"]["vk"], 0x12)

    def test_validated_settings_accepts_non_dict(self):
        cfg = validated_settings(None)
        self.assertEqual(cfg["model"]["preset"], DEFAULT_PRESET)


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


class PresetMappingTest(unittest.TestCase):
    def test_preset_to_engine_mapping(self):
        """Each preset must resolve to the correct engine (funasr vs whisper)."""
        self.assertEqual(PRESETS["sensevoice"]["engine"], "funasr")
        for name in ("whisper-small", "whisper-turbo",
                     "whisper-small-cantonese", "whisper-large-v2-cantonese"):
            self.assertEqual(PRESETS[name]["engine"], "whisper")

    def test_sensevoice_preset_params(self):
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["preset"] = "sensevoice"
        engine, source, device, compute_type = preset_params(cfg)
        self.assertEqual((engine, source), ("funasr", None))
        self.assertEqual((device, compute_type), ("cuda", "auto"))

    def test_whisper_hf_preset_params(self):
        """HF-backed whisper presets carry the size string as their source."""
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["preset"] = "whisper-turbo"
        engine, source, device, compute_type = preset_params(cfg)
        self.assertEqual((engine, source), ("whisper", "large-v3-turbo"))
        self.assertEqual((device, compute_type), ("cuda", "auto"))

    def test_ct2_presets_resolve_to_local_models_dir(self):
        """Cantonese presets must point into the repo-local .models dir."""
        cfg = copy.deepcopy(DEFAULTS)
        for preset, leaf in (("whisper-small-cantonese", "whisper-small-cantonese"),
                             ("whisper-large-v2-cantonese", "whisper-large-v2-cantonese")):
            cfg["model"]["preset"] = preset
            engine, source, device, compute_type = preset_params(cfg)
            self.assertEqual(engine, "whisper")
            self.assertTrue(source.endswith(os.path.join(".models", leaf)),
                            source)

    def test_whisper_preset_cpu_derives_int8(self):
        """preset_params must keep the CPU int8 derivation on whisper presets."""
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["preset"] = "whisper-small-cantonese"
        cfg["model"]["device"] = "cpu"
        cfg["model"]["compute_type"] = "float16"  # stale; should be overridden
        _, _, device, compute_type = preset_params(cfg)
        self.assertEqual((device, compute_type), ("cpu", "int8"))

    def test_resolve_whisper_source_keeps_hf_size_and_missing_dir_falls_back(self):
        """HF size strings pass through; a missing local CT2 dir falls to the
        bundled whisper-small-cantonese checkpoint (offline-safe)."""
        self.assertEqual(resolve_whisper_source("large-v3-turbo"), "large-v3-turbo")
        bundled = PRESETS["whisper-small-cantonese"]["source"]
        with tempfile.TemporaryDirectory() as d:
            missing = os.path.join(d, "no-such-dir")
            self.assertEqual(resolve_whisper_source(missing), bundled)

    def test_engine_fallback_prefers_bundled_cantonese_when_present(self):
        """engine_fallback_source returns the bundled CT2 dir when on disk,
        otherwise the HF small size."""
        bundled = PRESETS["whisper-small-cantonese"]["source"]
        if os.path.isdir(bundled):
            self.assertEqual(engine_fallback_source(), bundled)
        else:
            self.assertEqual(engine_fallback_source(), "small")

    def test_preset_for_source_maps_absolute_ct2_path_to_preset(self):
        pid = "whisper-large-v2-cantonese"
        source = PRESETS[pid]["source"]
        self.assertEqual(preset_for_source(source), pid)
        self.assertIsNone(preset_for_source("small"))
        self.assertIsNone(preset_for_source(None))

    def test_bundled_preset_options_empty_in_frozen(self):
        """A frozen build ships no checkpoints: no preset is pre-offered,
        downloaded models surface through the installed registry instead."""
        self.assertEqual(bundled_preset_options(frozen=True), ())

    def test_bundled_preset_options_all_in_dev(self):
        """A dev build keeps the full preset list."""
        self.assertEqual(bundled_preset_options(frozen=False), PRESET_OPTIONS)

    def test_auto_preset_params_works(self):
        """The json-only `auto` preset must resolve without crashing."""
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["preset"] = "auto"
        engine, source, device, compute_type = preset_params(cfg)
        self.assertEqual((engine, source), ("auto", None))
        self.assertEqual((device, compute_type), ("cuda", "auto"))

    def test_round_trip_preserves_preset(self):
        """Saving a chosen preset then reloading must keep it."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            original = copy.deepcopy(DEFAULTS)
            original["model"]["preset"] = "whisper-small-cantonese"
            save_settings(p, original)
            cfg = load_settings(p)
        self.assertEqual(cfg["model"]["preset"], "whisper-small-cantonese")

    def test_preset_sources_resolve_at_use_time(self):
        """CT2 preset sources follow a monkeypatched paths.models_dir."""
        import paths
        with tempfile.TemporaryDirectory() as d:
            original = paths.models_dir
            paths.models_dir = lambda: d
            try:
                source = PRESETS["whisper-small-cantonese"]["source"]
                self.assertEqual(
                    source, os.path.join(d, "whisper-small-cantonese"))
            finally:
                paths.models_dir = original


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
        self.assertEqual(model_params(cfg), ("medium", "cuda", "auto"))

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


class UiSectionTest(unittest.TestCase):
    def test_default_ui_section(self):
        """The ui section must default to system theme + the bubble accent."""
        with tempfile.TemporaryDirectory() as d:
            cfg = load_settings(os.path.join(d, "nope.json"))
        self.assertEqual(cfg["ui"]["theme"], "system")
        self.assertEqual(cfg["ui"]["accent"], "#22D2FF")
        self.assertIn("ui", DEFAULTS)

    def test_theme_round_trips(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            original = copy.deepcopy(DEFAULTS)
            original["ui"]["theme"] = "dark"
            original["ui"]["accent"] = "#123456"
            save_settings(p, original)
            cfg = load_settings(p)
        self.assertEqual(cfg["ui"]["theme"], "dark")
        self.assertEqual(cfg["ui"]["accent"], "#123456")

    def test_invalid_theme_falls_back_to_system(self):
        """An unknown theme must silently fall back to system."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"ui": {"theme": "sepia"}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["ui"]["theme"], "system")
        self.assertEqual(cfg["ui"]["accent"], "#22D2FF")

    def test_invalid_accent_falls_back_to_brand_accent(self):
        """A malformed accent colour must fall back to the default accent."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"ui": {"theme": "light", "accent": "blue"}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["ui"]["theme"], "light")
        self.assertEqual(cfg["ui"]["accent"], "#22D2FF")

    def test_ui_helpers_validate_theme_and_accent(self):
        """ui_theme/ui_accent must validate defensively like delivery_mode."""
        cfg = copy.deepcopy(DEFAULTS)
        self.assertEqual(ui_theme(cfg), "system")
        self.assertEqual(ui_accent(cfg), "#22D2FF")
        cfg["ui"]["theme"] = "bonk"
        cfg["ui"]["accent"] = "nope"
        self.assertEqual(ui_theme(cfg), "system")
        self.assertEqual(ui_accent(cfg), "#22D2FF")


class BackendLabelTest(unittest.TestCase):
    def test_funasr_label(self):
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["preset"] = "sensevoice"
        self.assertEqual(backend_label(cfg), "SenseVoiceSmall (cuda auto)")

    def test_whisper_hf_label(self):
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["preset"] = "whisper-turbo"
        self.assertEqual(backend_label(cfg),
                         "Whisper large-v3-turbo (cuda auto)")

    def test_whisper_local_label_marks_local(self):
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["preset"] = "whisper-large-v2-cantonese"
        label = backend_label(cfg)
        self.assertIn("Whisper large-v2 (Cantonese)", label)
        self.assertIn("· local", label)

    def test_auto_label(self):
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["preset"] = "auto"
        label = backend_label(cfg)
        self.assertTrue(label.startswith("Auto · SenseVoiceSmall"))


class InstalledRegistryTest(unittest.TestCase):
    def test_installed_defaults_to_empty(self):
        """A fresh config carries an empty model.installed registry."""
        with tempfile.TemporaryDirectory() as d:
            cfg = load_settings(os.path.join(d, "nope.json"))
        self.assertEqual(cfg["model"]["installed"], [])

    def test_installed_round_trips(self):
        """Registry entries survive save -> load unchanged."""
        entry = {
            "id": "demo-model", "engine": "whisper", "repo": "me/demo",
            "source_dir": "C:/models/demo", "languages": ["ja"],
            "size_bytes": 123, "builtin": False, "label": "Demo model",
        }
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            cfg = copy.deepcopy(DEFAULTS)
            cfg["model"]["installed"] = [entry]
            save_settings(p, cfg)
            loaded = load_settings(p)
        self.assertEqual(loaded["model"]["installed"], [entry])

    def test_malformed_entries_are_dropped(self):
        """Non-dict / malformed registry entries must not crash loading."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"model": {"installed": ["nope", {"id": "ok"}]}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["model"]["installed"], [])

    def test_installed_preset_resolves_engine_and_source(self):
        """preset_params must resolve an installed: preset via the registry."""
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["installed"] = [{
            "id": "custom-ja", "engine": "whisper", "repo": "me/ja",
            "source_dir": "C:\\models\\custom-ja", "languages": ["ja"],
            "size_bytes": 100, "builtin": False, "label": "Custom JA",
        }]
        cfg["model"]["preset"] = "installed:custom-ja"
        engine, source, device, compute_type = preset_params(cfg)
        self.assertEqual((engine, source), ("whisper", "C:\\models\\custom-ja"))
        self.assertEqual((device, compute_type), ("cuda", "auto"))

    def test_preset_options_include_non_builtin_installed(self):
        """The GUI dropdown list = bundled options + installed (non-builtin)."""
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["installed"] = [
            {"id": "custom-ja", "engine": "whisper", "repo": "me/ja",
             "source_dir": "C:/x", "languages": ["ja"], "size_bytes": 1,
             "builtin": False, "label": "Custom JA"},
            {"id": "whisper-large-v2-cantonese", "engine": "whisper",
             "repo": "simonl0909/x", "source_dir": "C:/y", "languages": [],
             "size_bytes": 1, "builtin": True, "label": "A"},
        ]
        opts = preset_options_for(cfg, frozen=False)
        self.assertIn("installed:custom-ja", opts)
        # adopted builtins already appear under their bundle preset id
        self.assertNotIn("installed:whisper-large-v2-cantonese", opts)
        self.assertIn("whisper-large-v2-cantonese", opts)

    def test_frozen_dropdown_shows_downloaded_models(self):
        """No-bundled-models regression: a frozen build must list installed
        models in the 模型 dropdown, or downloads become unselectable."""
        cfg = copy.deepcopy(DEFAULTS)
        cfg["model"]["installed"] = [
            {"id": "sensevoice", "engine": "funasr", "repo": "FunAudioLLM/x",
             "source_dir": "C:/m/sensevoice", "languages": ["zh"],
             "size_bytes": 1, "builtin": False, "label": "SenseVoiceSmall"},
        ]
        opts = preset_options_for(cfg, frozen=True)
        self.assertEqual(opts, ("installed:sensevoice",))

    def test_missing_installed_source_falls_back_gracefully(self):
        """An installed preset whose dir vanished resolves like a missing local
        checkpoint (bundled fallback), not a crash."""
        cfg = copy.deepcopy(DEFAULTS)
        with tempfile.TemporaryDirectory() as d:
            source_dir = os.path.join(d, "gone")
            cfg["model"]["installed"] = [{
                "id": "gone", "engine": "whisper", "repo": "me/gone",
                "source_dir": source_dir, "languages": [],
                "size_bytes": 1, "builtin": False, "label": "Gone",
            }]
            cfg["model"]["preset"] = "installed:gone"
            engine, source, device, compute_type = preset_params(cfg)
            self.assertEqual(engine, "whisper")
            self.assertEqual(resolve_whisper_source(source),
                             PRESETS["whisper-small-cantonese"]["source"])


class SettingsPathTest(unittest.TestCase):
    def test_path_is_namespaced_flag(self):
        """settings_path uses a 'flag' to name the file under a directory."""
        self.assertEqual(
            settings_path("C:/x", "myflag"), os.path.join("C:/x", "myflag.json"))


class GeneralSectionTest(unittest.TestCase):
    def test_start_at_login_defaults_false(self):
        """A fresh config must default start-at-login to off."""
        with tempfile.TemporaryDirectory() as d:
            cfg = load_settings(os.path.join(d, "nope.json"))
        self.assertFalse(cfg["general"]["start_at_login"])
        self.assertIn("general", DEFAULTS)

    def test_start_at_login_round_trips(self):
        """Saving the intent then reloading must preserve it."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            cfg = copy.deepcopy(DEFAULTS)
            cfg["general"]["start_at_login"] = True
            save_settings(p, cfg)
            loaded = load_settings(p)
        self.assertTrue(loaded["general"]["start_at_login"])

    def test_invalid_start_at_login_falls_back_to_false(self):
        """A non-bool value must silently fall back to off."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"general": {"start_at_login": "yes"}}, f)
            cfg = load_settings(p)
        self.assertFalse(cfg["general"]["start_at_login"])

    def test_onboarding_completed_defaults_false(self):
        """A fresh config must default onboarding_completed to False."""
        with tempfile.TemporaryDirectory() as d:
            cfg = load_settings(os.path.join(d, "nope.json"))
        self.assertIs(cfg["general"]["onboarding_completed"], False)
        self.assertIs(onboarding_completed(cfg), False)
        self.assertIn("onboarding_completed", DEFAULTS["general"])

    def test_onboarding_completed_round_trips(self):
        """True and False both survive save -> load unchanged."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            for value in (True, False):
                cfg = copy.deepcopy(DEFAULTS)
                cfg["general"]["onboarding_completed"] = value
                save_settings(p, cfg)
                loaded = load_settings(p)
                self.assertIs(loaded["general"]["onboarding_completed"], value)
                self.assertIs(onboarding_completed(loaded), value)

    def test_invalid_onboarding_completed_falls_back_to_false(self):
        """Non-bool values (including int 1/0) must silently fall back."""
        for bad in ("true", 1, 0, None, []):
            with self.subTest(value=bad):
                cfg = validated_settings(
                    {"general": {"onboarding_completed": bad}})
                self.assertIs(cfg["general"]["onboarding_completed"], False)
                with tempfile.TemporaryDirectory() as d:
                    p = os.path.join(d, "c.json")
                    with open(p, "w", encoding="utf-8") as f:
                        json.dump({"general": {"onboarding_completed": bad}}, f)
                    loaded = load_settings(p)
                self.assertIs(
                    loaded["general"]["onboarding_completed"], False)

    def test_installed_model_does_not_infer_onboarding_completed(self):
        """A settings file with installed models but no onboarding flag must
        still report onboarding_completed == False (no implicit migration)."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            installed = [{
                "id": "sensevoice", "engine": "funasr",
                "repo": "FunAudioLLM/SenseVoiceSmall",
                "source_dir": os.path.join(d, "sensevoice"),
                "languages": ["zh"], "size_bytes": 1, "builtin": False,
                "label": "SenseVoiceSmall",
            }]
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"model": {"installed": installed}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["model"]["installed"], installed)
        self.assertIs(cfg["general"]["onboarding_completed"], False)
        self.assertIs(onboarding_completed(cfg), False)

    def test_onboarding_completed_helper_handles_bad_shapes(self):
        """The helper must be defensive like start_at_login."""
        self.assertIs(onboarding_completed(None), False)
        self.assertIs(onboarding_completed({}), False)
        self.assertIs(onboarding_completed({"general": "bad"}), False)
        self.assertIs(
            onboarding_completed({"general": {"onboarding_completed": 1}}),
            False)
        self.assertIs(
            onboarding_completed({"general": {"onboarding_completed": True}}),
            True)


class AtomicSaveTest(unittest.TestCase):
    """save_settings must never hand a partial file to a concurrent reader."""

    @staticmethod
    def _distinct_cfgs():
        a = copy.deepcopy(DEFAULTS)
        a["language"] = "zh-CN"
        a["delivery_mode"] = "type"
        a["model"]["device"] = "cpu"
        b = copy.deepcopy(DEFAULTS)
        b["language"] = "en"
        b["delivery_mode"] = "paste"
        b["model"]["device"] = "cuda"
        b["recording"]["device"] = "Mic"
        return a, b

    def test_reader_never_observes_partial_or_default_cfg(self):
        """A writer loop + reader loop: every read is the full old or full new
        config, never a merged default or a partial JSON."""
        a, b = self._distinct_cfgs()
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "settings.json")
            save_settings(p, a)
            stop = threading.Event()
            errors = []
            seen = []

            def writer():
                for i in range(150):
                    save_settings(p, a if i % 2 else b)

            def reader():
                while not stop.is_set():
                    try:
                        cfg = load_settings(p)
                    except Exception as e:  # a partial JSON must never raise
                        errors.append(e)
                        return
                    if cfg["model"]["device"] not in ("cuda", "cpu"):
                        errors.append(ValueError("stale default observed"))
                        return
                    seen.append((cfg["language"], cfg["delivery_mode"],
                                 cfg["model"]["device"]))
                    if cfg["model"]["device"] == "cpu":
                        ok = (cfg["language"], cfg["delivery_mode"]) == ("zh-CN", "type")
                    else:
                        ok = (cfg["language"], cfg["delivery_mode"]) == ("en", "paste")
                    if not ok:
                        errors.append(ValueError("mixed config observed"))
                        return

            t = threading.Thread(target=writer)
            r = threading.Thread(target=reader)
            t.start(); r.start()
            t.join()
            stop.set()
            r.join()
        self.assertEqual(errors, [])
        self.assertTrue(seen)

    def test_crash_between_write_and_replace_keeps_old_file(self):
        """A failure after the temp write must leave the old settings intact."""
        import settings as settings_mod
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "settings.json")
            save_settings(p, self._distinct_cfgs()[0])
            before = open(p, encoding="utf-8").read()
            original_replace = os.replace

            def boom(src, dst):
                raise OSError("simulated crash")

            os.replace = boom
            try:
                with self.assertRaises(OSError):
                    save_settings(p, self._distinct_cfgs()[1])
            finally:
                os.replace = original_replace
            after = open(p, encoding="utf-8").read()
            leftovers = [n for n in os.listdir(d) if n != "settings.json"]
        self.assertEqual(after, before)
        self.assertEqual(leftovers, [])  # temp file cleaned up

    def test_save_never_leaves_temp_files_behind(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "settings.json")
            for i in range(10):
                cfg = copy.deepcopy(DEFAULTS)
                cfg["language"] = "en" if i % 2 else "yue"
                save_settings(p, cfg)
            leftovers = [n for n in os.listdir(d) if n != "settings.json"]
        self.assertEqual(leftovers, [])


class PromptOptionsTest(unittest.TestCase):
    def test_prompt_and_hotwords_default_empty_and_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = load_settings(os.path.join(d, "missing.json"))
            self.assertEqual(cfg["model"]["initial_prompt"], "")
            self.assertEqual(cfg["model"]["hotwords"], "")

            p = os.path.join(d, "settings.json")
            cfg["model"]["initial_prompt"] = "廣東話夾雜英文：model, bug"
            cfg["model"]["hotwords"] = "model build zip"
            save_settings(p, cfg)
            reloaded = load_settings(p)
        self.assertEqual(reloaded["model"]["initial_prompt"],
                         "廣東話夾雜英文：model, bug")
        self.assertEqual(reloaded["model"]["hotwords"], "model build zip")

    def test_invalid_prompt_and_hotwords_fall_back_to_empty(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "settings.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"model": {"initial_prompt": 123, "hotwords": ["a"]}}, f)
            cfg = load_settings(p)
        self.assertEqual(cfg["model"]["initial_prompt"], "")
        self.assertEqual(cfg["model"]["hotwords"], "")
