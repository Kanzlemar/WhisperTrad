# Tests for the model_manager module — the one deep seam for the 模型管理
# feature. Pure unittest: no Qt, no huggingface_hub, no GPU imports.
import copy
import os
import unittest

import model_manager as mm
import settings as settings_mod


class AdoptionTest(unittest.TestCase):
    def test_adopt_builtins_registers_bundled_models(self):
        """First run registers every bundled preset as a builtin installed entry."""
        cfg = mm.adopt_builtins(copy.deepcopy(settings_mod.DEFAULTS))
        ids = {e["id"] for e in settings_mod.installed_models(cfg)}
        self.assertEqual(ids, set(settings_mod.BUNDLED_PRESETS))

    def test_adopt_builtins_is_idempotent(self):
        """Adopting twice must not duplicate entries."""
        cfg = copy.deepcopy(settings_mod.DEFAULTS)
        cfg = mm.adopt_builtins(cfg)
        cfg = mm.adopt_builtins(cfg)
        self.assertEqual(len(settings_mod.installed_models(cfg)), len(settings_mod.BUNDLED_PRESETS))

    def test_adopted_entries_are_builtin_and_resolvable(self):
        """Bundled entries carry builtin=True and an absolute source dir."""
        cfg = mm.adopt_builtins(copy.deepcopy(settings_mod.DEFAULTS))
        entry = settings_mod.installed_entry(cfg, "whisper-large-v2-cantonese")
        self.assertTrue(entry["builtin"])
        self.assertEqual(entry["engine"], "whisper")
        self.assertTrue(os.path.isabs(mm.resolve_dir(entry)))

    def test_sensevoice_adoption_points_at_bundle_snapshot(self):
        """SenseVoice's source dir is the models dir sensevoice snapshot."""
        cfg = mm.adopt_builtins(copy.deepcopy(settings_mod.DEFAULTS))
        entry = settings_mod.installed_entry(cfg, "sensevoice")
        self.assertEqual(entry["engine"], "funasr")
        import paths
        self.assertEqual(mm.resolve_dir(entry),
                         os.path.join(paths.models_dir(), "sensevoice"))

    def test_adopt_keeps_existing_user_installs(self):
        """Adoption must not clobber non-builtin installed entries."""
        cfg = copy.deepcopy(settings_mod.DEFAULTS)
        cfg["model"]["installed"] = [{
            "id": "custom-ja", "engine": "whisper", "repo": "me/ja",
            "source_dir": "C:\\x", "languages": ["ja"], "size_bytes": 1,
            "builtin": False, "label": "Custom JA",
        }]
        cfg = mm.adopt_builtins(cfg)
        ids = {e["id"] for e in settings_mod.installed_models(cfg)}
        self.assertIn("custom-ja", ids)
        self.assertTrue(set(settings_mod.BUNDLED_PRESETS) <= ids)


class UninstallTest(unittest.TestCase):
    def _cfg_with(self, installed, preset=None):
        cfg = copy.deepcopy(settings_mod.DEFAULTS)
        cfg["model"]["installed"] = installed
        if preset is not None:
            cfg["model"]["preset"] = preset
        return cfg

    def _entry(self, model_id, source_dir=None, builtin=False):
        return {
            "id": model_id, "engine": "whisper", "repo": "me/" + model_id,
            "source_dir": source_dir or os.path.join("C:", os.sep, "x", model_id),
            "languages": ["ja"], "size_bytes": 1,
            "builtin": builtin, "label": model_id,
        }

    def test_active_model_cannot_be_deleted(self):
        cfg = self._cfg_with(
            [self._entry("a"), self._entry("b")], preset="installed:a")
        self.assertIsNotNone(mm.can_uninstall(cfg, "a"))
        self.assertIsNone(mm.can_uninstall(cfg, "b"))

    def test_builtin_active_by_preset_id_is_protected(self):
        cfg = self._cfg_with(
            [self._entry("whisper-large-v2-cantonese", builtin=True),
             self._entry("b")], preset="whisper-large-v2-cantonese")
        self.assertIsNotNone(mm.can_uninstall(cfg, "whisper-large-v2-cantonese"))

    def test_last_model_cannot_be_deleted(self):
        cfg = self._cfg_with([self._entry("only")], preset="sensevoice")
        self.assertEqual(mm.can_uninstall(cfg, "only"), "要至少留返一個模型")
        cfg2 = self._cfg_with([self._entry("a"), self._entry("b")],
                              preset="sensevoice")
        self.assertIsNone(mm.can_uninstall(cfg2, "b"))
        # deleting leaves exactly one -> the survivor cannot then be deleted
        cfg2 = mm.uninstall(cfg2, "b")
        self.assertIsNotNone(mm.can_uninstall(cfg2, "a"))

    def test_uninstall_removes_registry_and_files(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            model_dir = os.path.join(d, "model-ja")
            os.makedirs(model_dir)
            with open(os.path.join(model_dir, "model.bin"), "wb") as f:
                f.write(b"x")
            cfg = self._cfg_with(
                [self._entry("ja", source_dir=model_dir), self._entry("b")])
            cfg = mm.uninstall(cfg, "ja")
            self.assertNotIn("ja", {e["id"] for e in settings_mod.installed_models(cfg)})
            self.assertFalse(os.path.isdir(model_dir))

    def test_uninstall_blocked_raises(self):
        cfg = self._cfg_with([self._entry("only")], preset="installed:only")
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
        cfg = mm.adopt_builtins(copy.deepcopy(settings_mod.DEFAULTS))
        cfg = cfg
        # adopt silently when builtin dir missing is a reinstall path; a live copy blocks
        spec = self._spec(mid="whisper-large-v2-cantonese")
        entry = settings_mod.installed_entry(cfg, spec["id"])
        self.assertTrue(entry["builtin"])
        with self.assertRaises(RuntimeError):
            mm.install(cfg, spec, backend, base_dir=self.base)

    def test_install_cleans_up_partial_dir_on_failure(self):
        backend = FakeBackend(fail=True)
        with self.assertRaises(RuntimeError):
            mm.install(copy.deepcopy(settings_mod.DEFAULTS), self._spec(),
                       backend, base_dir=self.base)
        self.assertFalse(os.path.isdir(os.path.join(self.base, "demo")))

    def test_install_replaces_missing_builtin(self):
        """Reinstalling a bundled model whose checkpoint dir is gone keeps the
        same id but marks the fresh download non-builtin."""
        backend = FakeBackend()
        cfg = mm.adopt_builtins(copy.deepcopy(settings_mod.DEFAULTS))
        missing = "Z:\\gone\\sensevoice"
        spec = self._spec(mid="sensevoice", engine="funasr")
        # simulate the deleted builtin: drop source dir / registry entry gone
        cfg["model"]["installed"] = [e for e in settings_mod.installed_models(cfg)
                                     if e["id"] != "sensevoice"]
        cfg = mm.install(cfg, spec, backend, base_dir=self.base)
        entry = settings_mod.installed_entry(cfg, "sensevoice")
        self.assertFalse(entry["builtin"])
        self.assertTrue(os.path.isdir(entry["source_dir"]))

    def test_spec_from_repo_rejects_bare_names(self):
        with self.assertRaises(RuntimeError):
            mm.spec_from_repo("not-a-repo")

    def test_spec_from_repo_slugs_and_flags_convert(self):
        spec = mm.spec_from_repo("owner/some-fine-tune")
        self.assertEqual(spec["id"], "some-fine-tune")
        self.assertEqual(spec["repo"], "owner/some-fine-tune")
        self.assertEqual(spec["engine"], "whisper")
        self.assertIsNone(spec["convert"])  # detected at install time


if __name__ == "__main__":
    unittest.main()
