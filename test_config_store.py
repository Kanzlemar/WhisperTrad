# Tests for the config store module (config_store).
# Pure unittest: tempdir + injected loader/writer fakes; no Win32, no Qt.
import copy
import json
import os
import tempfile
import unittest

import config_store
import settings as settings_mod
from config_store import ConfigStore, for_path
from settings import DEFAULTS, load_settings, validated_settings


class ConfigStoreSnapshotTest(unittest.TestCase):
    def setUp(self):
        config_store.reset()
        self.addCleanup(config_store.reset)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "settings.json")

    def _write(self, cfg):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(cfg, f)

    def test_get_returns_the_validated_snapshot(self):
        self._write({"language": "yue"})
        store = ConfigStore(self.path)
        self.assertEqual(store.get()["language"], "yue")
        self.assertEqual(store.get()["model"]["preset"],
                         settings_mod.DEFAULT_PRESET)

    def test_absent_file_yields_defaults(self):
        store = ConfigStore(self.path)
        self.assertEqual(store.get()["language"], "auto")

    def test_get_returns_an_independent_copy(self):
        self._write({"language": "yue"})
        store = ConfigStore(self.path)
        cfg = store.get()
        cfg["language"] = "en"
        self.assertEqual(store.get()["language"], "yue")

    def test_for_path_uses_a_fresh_store_for_a_different_path(self):
        config_store.start(self.path)
        other = os.path.join(self.tmp.name, "other.json")
        store = for_path(other)
        self.assertEqual(store.path, os.path.abspath(other))

    def test_for_path_reuses_the_process_store_with_the_same_path(self):
        started = config_store.start(self.path)
        self.assertIs(for_path(self.path), started)
        self.assertIs(for_path(os.path.normcase(self.path)), started)

    def test_path_is_absolute(self):
        store = for_path("relative.json")
        self.assertTrue(os.path.isabs(store.path))


class ConfigStorePersistenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "settings.json")

    def test_replace_persists_validated_config(self):
        store = ConfigStore(self.path)
        cfg = copy.deepcopy(DEFAULTS)
        cfg["language"] = "zh-CN"
        cfg["delivery_mode"] = "type"
        store.replace(cfg)
        self.assertEqual(store.get()["language"], "zh-CN")
        self.assertEqual(load_settings(self.path)["delivery_mode"], "type")

    def test_replace_drops_stale_keys_from_snapshot_and_disk(self):
        store = ConfigStore(self.path)
        store.replace({"output_mode": "type", "language": "yue"})
        self.assertNotIn("output_mode", store.get())
        with open(self.path, encoding="utf-8") as f:
            on_disk = json.load(f)
        self.assertNotIn("output_mode", on_disk)

    def test_replace_normalizes_invalid_values(self):
        store = ConfigStore(self.path)
        store.replace({"model": {"size": "enormous"}})
        self.assertEqual(store.get()["model"]["size"], "small")

    def test_replace_accepts_non_dict_as_defaults(self):
        store = ConfigStore(self.path)
        store.replace(None)
        self.assertEqual(store.get()["language"], "auto")

    def test_a_new_store_loads_what_replace_wrote(self):
        store = ConfigStore(self.path)
        cfg = copy.deepcopy(DEFAULTS)
        cfg["hotkey"]["vk"] = 0x12
        store.replace(cfg)
        fresh = ConfigStore(self.path)
        self.assertEqual(fresh.get()["hotkey"]["vk"], 0x12)

    def test_writer_is_the_single_save_path(self):
        calls = []

        def fake_writer(path, cfg):
            calls.append((path, copy.deepcopy(cfg)))

        store = ConfigStore(self.path, writer=fake_writer)
        store.replace({"language": "en"})
        self.assertEqual(len(calls), 1)
        written = calls[0][1]
        self.assertEqual(written["language"], "en")
        self.assertEqual(written["model"]["preset"],
                         settings_mod.DEFAULT_PRESET)

    def test_loader_is_used_at_construction(self):
        calls = []

        def fake_loader(path):
            calls.append(path)
            return validated_settings({"language": "yue"})

        store = ConfigStore(self.path, loader=fake_loader)
        self.assertEqual(calls, [self.path])
        self.assertEqual(store.get()["language"], "yue")


class ConfigStoreSubscriptionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "settings.json")

    def test_subscribers_are_notified_of_each_replace(self):
        store = ConfigStore(self.path)
        seen = []
        store.subscribe(lambda cfg: seen.append(cfg["language"]))
        store.replace({"language": "yue"})
        store.replace({"language": "en"})
        self.assertEqual(seen, ["yue", "en"])

    def test_subscriber_receives_the_validated_snapshot(self):
        store = ConfigStore(self.path)
        got = []
        store.subscribe(lambda cfg: got.append(cfg))
        store.replace({"output_mode": "type", "language": "zh-CN"})
        self.assertNotIn("output_mode", got[0])
        self.assertEqual(got[0]["language"], "zh-CN")

    def test_get_does_not_notify(self):
        store = ConfigStore(self.path)
        seen = []
        store.subscribe(lambda cfg: seen.append(cfg))
        store.get()
        self.assertEqual(seen, [])

    def test_unsubscribe_stops_notifications(self):
        store = ConfigStore(self.path)
        seen_a, seen_b = [], []

        def a(cfg):
            seen_a.append(cfg["language"])

        def b(cfg):
            seen_b.append(cfg["language"])

        store.subscribe(a)
        store.subscribe(b)
        store.unsubscribe(a)
        store.replace({"language": "yue"})
        self.assertEqual(seen_a, [])
        self.assertEqual(seen_b, ["yue"])

    def test_a_subscriber_error_never_breaks_the_save(self):
        store = ConfigStore(self.path)

        def boom(cfg):
            raise RuntimeError("subscriber bug")

        store.subscribe(boom)
        store.replace({"language": "yue"})
        self.assertEqual(store.get()["language"], "yue")

    def test_replace_notifies_snapshot_swap_then_subscribers(self):
        """Subscribers observe the new snapshot through get()."""
        store = ConfigStore(self.path)
        after = []
        store.subscribe(lambda cfg: after.append(store.get()["language"]))
        store.replace({"language": "yue"})
        self.assertEqual(after, ["yue"])


if __name__ == "__main__":
    unittest.main()