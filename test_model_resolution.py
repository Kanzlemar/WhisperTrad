# test_model_resolution.py - the one owner of "which model runs".
# Bundled-vs-installed preference, missing-checkpoint fallbacks, the label
# owner and the one-id-space facts are pinned here; settings and model_manager
# delegate onto the module (settings/model_manager suites stay green).
import copy
import os
import tempfile
import unittest

import model_manager as mm
import model_resolution as mr
import paths
import settings as settings_mod


def _cfg(preset="whisper-large-v2-cantonese", installed=None, device="cuda"):
    cfg = copy.deepcopy(settings_mod.DEFAULTS)
    cfg["model"]["preset"] = preset
    if installed is not None:
        cfg["model"]["installed"] = installed
    if device is not None:
        cfg["model"]["device"] = device
    return cfg


class OneIdSpaceTest(unittest.TestCase):
    def test_every_catalog_and_preset_id_has_an_engine_fact(self):
        """Catalog ids and preset ids are one id vocabulary."""
        ids = set(mr.PRESET_IDS) | set(mm.CATALOG)
        self.assertTrue(ids <= set(mr.MODEL_DEFS))
        for pid in ids:
            self.assertIn("engine", mr.MODEL_DEFS[pid], pid)

    def test_catalog_entries_derive_engine_from_the_one_table(self):
        for pid, entry in mm.catalog().items():
            self.assertEqual(entry["engine"], mr.engine_of(pid))

    def test_preset_view_is_a_subset_of_the_one_table(self):
        for pid in mr.PRESET_IDS:
            self.assertEqual(settings_mod.PRESETS[pid]["engine"],
                             mr.MODEL_DEFS[pid]["engine"])

    def test_bundled_ids_are_empty_no_model_ships(self):
        """The bundle ships no checkpoints, so no preset id is bundled."""
        self.assertEqual(mr.BUNDLED_IDS, ())

    def test_label_owner_is_the_one_table(self):
        expected = {pid: mr.MODEL_DEFS[pid]["label"] for pid in mr.PRESET_OPTIONS}
        self.assertEqual(dict(settings_mod.PRESET_LABELS), expected)


class ResolveTest(unittest.TestCase):
    def test_local_cantonese_preset_resolves_local_dir(self):
        engine, source = mr.resolve(_cfg(), "whisper-small-cantonese")
        self.assertEqual(engine, "whisper")
        self.assertEqual(source, mr.preset_source("whisper-small-cantonese"))

    def test_default_preset_is_sensevoice(self):
        """First-run default: the smallest catalog model, zh/yue/en/ja/ko."""
        self.assertEqual(mr.DEFAULT_PRESET, "sensevoice")

    def test_hf_preset_keeps_size_string(self):
        self.assertEqual(mr.resolve(_cfg(), "whisper-turbo"),
                         ("whisper", "large-v3-turbo"))

    def test_sensevoice_and_auto_have_no_source(self):
        self.assertEqual(mr.resolve(_cfg(), "sensevoice"), ("funasr", None))
        self.assertEqual(mr.resolve(_cfg(), "auto"), ("auto", None))

    def test_unknown_preset_falls_back_to_default(self):
        engine, source = mr.resolve(_cfg(), "nope")
        self.assertEqual(engine, mr.MODEL_DEFS[mr.DEFAULT_PRESET]["engine"])
        self.assertEqual(source, mr.preset_source(mr.DEFAULT_PRESET))

    def test_missing_preset_key_uses_default(self):
        cfg = _cfg()
        del cfg["model"]["preset"]
        engine, source = mr.resolve(cfg)
        self.assertEqual(engine, mr.MODEL_DEFS[mr.DEFAULT_PRESET]["engine"])
        self.assertEqual(source, mr.preset_source(mr.DEFAULT_PRESET))

    def test_installed_preset_resolves_via_registry(self):
        installed = [{"id": "custom-ja", "engine": "whisper", "repo": "me/ja",
                      "source_dir": r"C:\models\custom-ja", "languages": ["ja"],
                      "size_bytes": 100, "builtin": False, "label": "Custom JA"}]
        engine, source = mr.resolve(_cfg(installed=installed), "installed:custom-ja")
        self.assertEqual((engine, source), ("whisper", r"C:\models\custom-ja"))

    def test_installed_preset_with_vacant_registry_entry_falls_back(self):
        engine, source = mr.resolve(_cfg(), "installed:gone")
        self.assertEqual(engine, mr.MODEL_DEFS[mr.DEFAULT_PRESET]["engine"])
        self.assertEqual(source, mr.preset_source(mr.DEFAULT_PRESET))

    def test_reinstalled_model_prefers_registry_dir_on_disk(self):
        """A re-downloaded model whose bare preset id is active resolves to
        the writable registry copy instead of the (missing) bundled path."""
        with tempfile.TemporaryDirectory() as d:
            installed = [{"id": "whisper-large-v2-cantonese", "engine": "whisper",
                          "repo": "simonl0909/x", "source_dir": d, "languages": [],
                          "size_bytes": 1, "builtin": False, "label": "X"}]
            engine, source = mr.resolve(_cfg(installed=installed),
                                        "whisper-large-v2-cantonese")
            self.assertEqual((engine, source), ("whisper", d))

    def test_registry_entry_with_missing_dir_keeps_preset_source(self):
        """A vanished checkpoint dir resolves like a missing local preset."""
        missing = os.path.join("Z:", os.sep, "no", "such", "dir")
        installed = [{"id": "whisper-large-v2-cantonese", "engine": "whisper",
                      "repo": "simonl0909/x", "source_dir": missing, "languages": [],
                      "size_bytes": 1, "builtin": False, "label": "X"}]
        engine, source = mr.resolve(_cfg(installed=installed),
                                    "whisper-large-v2-cantonese")
        self.assertEqual(engine, "whisper")
        self.assertEqual(source, mr.preset_source("whisper-large-v2-cantonese"))

    def test_local_sources_resolve_at_use_time(self):
        """CT2 preset sources follow a monkeypatched paths.models_dir."""
        with tempfile.TemporaryDirectory() as d:
            original = paths.models_dir
            paths.models_dir = lambda: d
            try:
                _, source = mr.resolve(_cfg(), "whisper-small-cantonese")
                self.assertEqual(source,
                                 os.path.join(d, "whisper-small-cantonese"))
            finally:
                paths.models_dir = original


class LabelOwnerTest(unittest.TestCase):
    def test_bundled_labels(self):
        self.assertEqual(mr.label_of("sensevoice"), "SenseVoiceSmall")
        self.assertEqual(mr.label_of("whisper-large-v2-cantonese"),
                         "Whisper large-v2 (Cantonese)")

    def test_installed_preset_uses_registry_label(self):
        installed = [{"id": "custom-ja", "engine": "whisper", "repo": "me/ja",
                      "source_dir": "C:/x", "languages": ["ja"], "size_bytes": 1,
                      "builtin": False, "label": "Custom JA"}]
        self.assertEqual(mr.label_of("installed:custom-ja",
                                     _cfg(installed=installed)), "Custom JA")

    def test_installed_preset_without_label_uses_stripped_id(self):
        installed = [{"id": "custom-ja", "engine": "whisper", "repo": "me/ja",
                      "source_dir": "C:/x", "languages": ["ja"], "size_bytes": 1,
                      "builtin": False}]
        self.assertEqual(mr.label_of("installed:custom-ja",
                                     _cfg(installed=installed)), "custom-ja")

    def test_unknown_id_falls_back_to_the_id(self):
        self.assertEqual(mr.label_of("nope"), "nope")


class BackendLabelTest(unittest.TestCase):
    def test_sensevoice_label(self):
        self.assertEqual(mr.backend_label(_cfg("sensevoice")),
                         "SenseVoiceSmall (cuda float16)")

    def test_local_whisper_marks_local(self):
        self.assertEqual(mr.backend_label(_cfg("whisper-large-v2-cantonese")),
                         "Whisper large-v2 (Cantonese) (cuda float16 · local)")

    def test_hf_whisper_has_no_local_marker(self):
        self.assertEqual(mr.backend_label(_cfg("whisper-turbo")),
                         "Whisper large-v3-turbo (cuda float16)")

    def test_auto_label(self):
        self.assertEqual(mr.backend_label(_cfg("auto")),
                         "Auto · SenseVoiceSmall + faster-whisper (cuda float16)")

    def test_cpu_derives_int8(self):
        cfg = _cfg("whisper-small-cantonese", device="cpu")
        cfg["model"]["compute_type"] = "float16"  # stale; overridden
        self.assertEqual(mr.backend_label(cfg),
                         "Whisper small (Cantonese) (cpu int8 · local)")


class FallbackTest(unittest.TestCase):
    def test_resolve_whisper_source_keeps_hf_size(self):
        self.assertEqual(mr.resolve_whisper_source("large-v3-turbo"),
                         "large-v3-turbo")

    def test_resolve_whisper_source_falls_back_to_bundled_when_missing(self):
        missing = os.path.join("Z:", os.sep, "no", "such", "dir")
        self.assertEqual(mr.resolve_whisper_source(missing),
                         mr.bundled_fallback_source())

    def test_bundled_fallback_is_the_cantonese_checkpoint(self):
        self.assertEqual(mr.bundled_fallback_source(),
                         mr.preset_source("whisper-small-cantonese"))

    def test_engine_fallback_prefers_bundled_when_on_disk(self):
        """The bundled fallback path only exists in a dev checkout with a
        downloaded model; the HF `small` size stays the dev-loop ladder."""
        bundled = mr.bundled_fallback_source()
        if os.path.isdir(bundled):
            self.assertEqual(mr.engine_fallback_source(), bundled)
        else:
            self.assertEqual(mr.engine_fallback_source(), "small")

    def test_preset_for_source_maps_absolute_ct2_path_to_preset(self):
        pid = "whisper-large-v2-cantonese"
        source = mr.preset_source(pid)
        self.assertEqual(mr.preset_for_source(source), pid)
        self.assertIsNone(mr.preset_for_source("small"))
        self.assertIsNone(mr.preset_for_source(None))


class OptionsTest(unittest.TestCase):
    def test_bundled_preset_options_frozen_is_empty(self):
        """A frozen build ships no checkpoints, so no preset is pre-offered;
        downloaded models appear via the installed registry."""
        self.assertEqual(mr.bundled_preset_options(frozen=True), ())

    def test_bundled_preset_options_all_in_dev(self):
        self.assertEqual(mr.bundled_preset_options(frozen=False),
                         mr.PRESET_OPTIONS)

    def test_frozen_dropdown_shows_downloaded_models(self):
        """The no-bundled-models regression: a frozen build must still list
        every installed (downloaded) model, or the dropdown is empty and the
        user can never select what 模型管理 installed."""
        installed = [
            {"id": "sensevoice", "engine": "funasr", "repo": "FunAudioLLM/x",
             "source_dir": "C:/m/sensevoice", "languages": ["zh"],
             "size_bytes": 1, "builtin": False, "label": "SenseVoiceSmall"},
            {"id": "whisper-large-v2-cantonese", "engine": "whisper",
             "repo": "simonl0909/x", "source_dir": "C:/y", "languages": [],
             "size_bytes": 1, "builtin": False, "label": "A"},
        ]
        opts = mr.preset_options_for(_cfg(installed=installed), frozen=True)
        self.assertEqual(opts, ("installed:sensevoice",
                                "installed:whisper-large-v2-cantonese"))

    def test_preset_options_include_non_builtin_installed(self):
        installed = [
            {"id": "custom-ja", "engine": "whisper", "repo": "me/ja",
             "source_dir": "C:/x", "languages": ["ja"], "size_bytes": 1,
             "builtin": False, "label": "Custom JA"},
            {"id": "whisper-large-v2-cantonese", "engine": "whisper",
             "repo": "simonl0909/x", "source_dir": "C:/y", "languages": [],
             "size_bytes": 1, "builtin": True, "label": "A"},
        ]
        opts = mr.preset_options_for(_cfg(installed=installed), frozen=False)
        self.assertIn("installed:custom-ja", opts)
        self.assertNotIn("installed:whisper-large-v2-cantonese", opts)
        self.assertIn("whisper-large-v2-cantonese", opts)


class EngineOfTest(unittest.TestCase):
    def test_preset_and_catalog_ids(self):
        self.assertEqual(mr.engine_of("sensevoice"), "funasr")
        self.assertEqual(mr.engine_of("whisper-tiny"), "whisper")
        self.assertIsNone(mr.engine_of("nope"))

    def test_installed_preset_via_registry(self):
        installed = [{"id": "ja", "engine": "whisper", "repo": "me/ja",
                      "source_dir": "C:/x", "languages": [], "size_bytes": 1,
                      "builtin": False, "label": "J"}]
        self.assertEqual(mr.engine_of("installed:ja",
                                      _cfg(installed=installed)), "whisper")
        self.assertIsNone(mr.engine_of("installed:gone",
                                       _cfg(installed=installed)))


class SettingsDelegationTest(unittest.TestCase):
    def test_settings_preset_params_matches_resolve(self):
        for preset in ("sensevoice", "whisper-turbo", "whisper-large-v2-cantonese"):
            cfg = _cfg(preset)
            engine, source, _, _ = settings_mod.preset_params(cfg)
            self.assertEqual((engine, source), mr.resolve(cfg, preset))

    def test_settings_preset_label_delegates(self):
        for preset in ("sensevoice", "whisper-turbo", "nope"):
            self.assertEqual(settings_mod.preset_label(preset),
                             mr.label_of(preset))

    def test_settings_backend_label_delegates(self):
        cfg = _cfg("whisper-turbo")
        self.assertEqual(settings_mod.backend_label(cfg), mr.backend_label(cfg))


if __name__ == "__main__":
    unittest.main()