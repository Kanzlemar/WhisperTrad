# Tests for the model_manager module — the one deep seam for the 模型管理
# feature. Pure unittest: no Qt, no huggingface_hub, no GPU imports.
import copy
import os
import unittest

import model_manager as mm
import settings as settings_mod


def _entry(model_id, builtin=False, source_dir=None):
    return {
        "id": model_id, "engine": "whisper", "repo": "me/" + model_id,
        "source_dir": source_dir or os.path.join("C:", os.sep, "x", model_id),
        "languages": ["ja"], "size_bytes": 1,
        "builtin": builtin, "label": model_id,
    }


class AdoptionTest(unittest.TestCase):
    def test_adopt_builtins_starts_empty(self):
        """The bundle ships no models: a fresh config's registry stays empty."""
        cfg = mm.adopt_builtins(copy.deepcopy(settings_mod.DEFAULTS))
        self.assertEqual(settings_mod.installed_models(cfg), [])

    def test_adopt_builtins_drops_legacy_builtin_entries(self):
        """Older versions adopted bundled models (builtin=True) into the
        registry; with no bundled checkpoints those entries are phantom rows
        pointing at a vanished _internal/model dir and must be cleaned."""
        cfg = copy.deepcopy(settings_mod.DEFAULTS)
        cfg["model"]["installed"] = [
            _entry("whisper-large-v2-cantonese", builtin=True),
            _entry("custom-ja"),
        ]
        cfg = mm.adopt_builtins(cfg)
        ids = {e["id"] for e in settings_mod.installed_models(cfg)}
        self.assertEqual(ids, {"custom-ja"})

    def test_adopt_builtins_is_idempotent(self):
        cfg = copy.deepcopy(settings_mod.DEFAULTS)
        cfg["model"]["installed"] = [_entry("custom-ja")]
        once = mm.adopt_builtins(cfg)
        twice = mm.adopt_builtins(once)
        self.assertEqual(once, twice)


class UninstallTest(unittest.TestCase):
    def _cfg_with(self, installed, preset=None):
        cfg = copy.deepcopy(settings_mod.DEFAULTS)
        cfg["model"]["installed"] = installed
        if preset is not None:
            cfg["model"]["preset"] = preset
        return cfg

    def test_active_model_cannot_be_deleted(self):
        cfg = self._cfg_with(
            [_entry("a"), _entry("b")], preset="installed:a")
        self.assertIsNotNone(mm.can_uninstall(cfg, "a"))
        self.assertIsNone(mm.can_uninstall(cfg, "b"))

    def test_active_model_by_bare_preset_id_is_protected(self):
        cfg = self._cfg_with(
            [_entry("whisper-large-v2-cantonese"), _entry("b")],
            preset="whisper-large-v2-cantonese")
        self.assertIsNotNone(mm.can_uninstall(cfg, "whisper-large-v2-cantonese"))

    def test_last_model_can_be_deleted(self):
        """Zero installed models is a legal state: the app then prompts the
        user to download one, so the last model must stay deletable."""
        cfg = self._cfg_with([_entry("only")], preset="sensevoice")
        self.assertIsNone(mm.can_uninstall(cfg, "only"))
        cfg2 = self._cfg_with([_entry("a"), _entry("b")], preset="sensevoice")
        cfg2 = mm.uninstall(cfg2, "b")
        self.assertIsNone(mm.can_uninstall(cfg2, "a"))
        self.assertEqual(settings_mod.installed_models(mm.uninstall(cfg2, "a")), [])

    def test_uninstall_removes_registry_and_files(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            model_dir = os.path.join(d, "model-ja")
            os.makedirs(model_dir)
            with open(os.path.join(model_dir, "model.bin"), "wb") as f:
                f.write(b"x")
            cfg = self._cfg_with(
                [_entry("ja", source_dir=model_dir), _entry("b")])
            cfg = mm.uninstall(cfg, "ja")
            self.assertNotIn("ja", {e["id"] for e in settings_mod.installed_models(cfg)})
            self.assertFalse(os.path.isdir(model_dir))

    def test_uninstall_blocked_raises(self):
        cfg = self._cfg_with([_entry("only")], preset="installed:only")
        with self.assertRaises(RuntimeError):
            mm.uninstall(cfg, "only")


class CatalogTest(unittest.TestCase):
    def test_search_by_japanese_alias_returns_shortlist(self):
        results = mm.search("日文")
        self.assertEqual([e["id"] for e in results],
                         mm.LANGUAGE_SHORTLIST["ja"])

    def test_search_english_term_matches(self):
        results = mm.search("Japanese")
        self.assertEqual([e["id"] for e in results],
                         mm.LANGUAGE_SHORTLIST["ja"])

    def test_search_by_model_name(self):
        results = mm.search("turbo")
        self.assertTrue(any(e["id"] == "whisper-large-v3-turbo" for e in results))

    def test_empty_query_returns_whole_catalog(self):
        self.assertEqual(len(mm.search("")), len(mm.CATALOG))

    def test_recommend_language_shortlist(self):
        ids = [e["id"] for e in mm.recommend("ko")]
        self.assertEqual(ids, mm.LANGUAGE_SHORTLIST["ko"])
        self.assertEqual(mm.recommend("xx"), [])

    def test_catalog_entries_carry_convert_flag(self):
        self.assertTrue(mm.CATALOG["whisper-small-cantonese"]["convert"])
        self.assertFalse(mm.CATALOG["whisper-large-v3-turbo"]["convert"])

    def test_catalog_entries_derive_engine_from_the_one_table(self):
        """Catalog rows do not re-encode engine; catalog() derives it."""
        self.assertNotIn("engine", mm.CATALOG["sensevoice"])
        self.assertEqual(mm.catalog()["sensevoice"]["engine"], "funasr")
        self.assertEqual(mm.catalog()["whisper-large-v3-turbo"]["engine"], "whisper")


class FakeBackend:
    """Stand-in for the hub acquirer: writes files locally, no network."""

    def __init__(self, planned=10, fail=False):
        self.planned = planned
        self.fail = fail
        self.calls = []

    def planned_size(self, spec):
        self.calls.append(("planned", spec["repo"]))
        return self.planned

    def install(self, spec, dest_dir, progress=None, cancel=None):
        self.calls.append(("install", spec["repo"], dest_dir))
        os.makedirs(dest_dir, exist_ok=True)
        with open(os.path.join(dest_dir, "model.bin"), "wb") as f:
            f.write(b"weights")
        if self.fail:
            raise RuntimeError("network boom")
        if progress:
            progress(10, 10, "downloading")


class InstallTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.base = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def _spec(self, mid="demo", engine="whisper"):
        return {
            "id": mid, "engine": engine, "repo": "me/" + mid,
            "convert": False, "languages": ["ja"], "size_bytes": 10,
            "label": "Demo",
        }

    def test_install_registers_and_copies_files(self):
        backend = FakeBackend()
        cfg = mm.install(copy.deepcopy(settings_mod.DEFAULTS), self._spec(),
                         backend, base_dir=self.base)
        entry = settings_mod.installed_entry(cfg, "demo")
        self.assertIsNotNone(entry)
        self.assertFalse(entry["builtin"])
        self.assertTrue(os.path.isdir(entry["source_dir"]))
        self.assertTrue(os.path.isfile(os.path.join(entry["source_dir"],
                                                    "model.bin")))

    def test_install_reports_progress(self):
        seen = []
        backend = FakeBackend()
        mm.install(copy.deepcopy(settings_mod.DEFAULTS), self._spec(),
                   backend, progress=lambda *a: seen.append(a), base_dir=self.base)
        self.assertTrue(seen)
        self.assertEqual(seen[-1][:2], (10, 10))

    def test_install_blocked_when_already_present(self):
        backend = FakeBackend()
        live_dir = os.path.join(self.base, "whisper-large-v2-cantonese")
        os.makedirs(live_dir)
        cfg = copy.deepcopy(settings_mod.DEFAULTS)
        cfg["model"]["installed"] = [
            _entry("whisper-large-v2-cantonese", source_dir=live_dir)]
        spec = self._spec(mid="whisper-large-v2-cantonese")
        with self.assertRaises(RuntimeError):
            mm.install(cfg, spec, backend, base_dir=self.base)

    def test_install_cleans_up_partial_dir_on_failure(self):
        backend = FakeBackend(fail=True)
        with self.assertRaises(RuntimeError):
            mm.install(copy.deepcopy(settings_mod.DEFAULTS), self._spec(),
                       backend, base_dir=self.base)
        self.assertFalse(os.path.isdir(os.path.join(self.base, "demo")))

    def test_spec_from_repo_rejects_bare_names(self):
        with self.assertRaises(RuntimeError):
            mm.spec_from_repo("not-a-repo")

    def test_spec_from_repo_slugs_and_flags_convert(self):
        spec = mm.spec_from_repo("owner/some-fine-tune")
        self.assertEqual(spec["id"], "some-fine-tune")
        self.assertEqual(spec["repo"], "owner/some-fine-tune")
        self.assertEqual(spec["engine"], "whisper")
        self.assertIsNone(spec["convert"])  # detected at install time


class VramRequirementTest(unittest.TestCase):
    """The measured VRAM 需求 table (GPU 分析): one source, no guesses."""

    def test_every_catalog_model_has_its_measured_types(self):
        import model_resolution as mr
        for model_id in mm.CATALOG:
            types = (("float16",) if mr.engine_of(model_id) == "funasr"
                     else ("float16", "int8_float16"))
            for compute_type in types:
                self.assertIsNotNone(
                    mm.vram_requirement(model_id, compute_type),
                    "%s %s has no measured VRAM peak" % (model_id, compute_type))

    def test_requirement_is_peak_plus_one_gb_headroom(self):
        peak = mm.VRAM_PEAKS_MIB[("whisper-small", "float16")]
        self.assertEqual(mm.vram_requirement("whisper-small", "float16"),
                         {"min_mib": peak,
                          "rec_mib": peak + mm.VRAM_HEADROOM_MIB})
        self.assertEqual(mm.VRAM_HEADROOM_MIB, 1024)

    def test_unmeasured_pairs_are_none_not_guessed(self):
        self.assertIsNone(mm.vram_requirement("whisper-small", "float32"))
        self.assertIsNone(mm.vram_requirement("no-such-model", "float16"))
        self.assertIsNone(mm.vram_requirement("sensevoice", "int8_float16"))

    def test_measured_values_are_plausible_peaks(self):
        for (model_id, compute_type), peak in mm.VRAM_PEAKS_MIB.items():
            self.assertIn(model_id, mm.CATALOG)
            self.assertIn(compute_type, ("float16", "int8_float16"))
            self.assertGreater(peak, 0)


if __name__ == "__main__":
    unittest.main()
