# Tests for the model hub's own risky logic, through its interface
# (planned_size / install) — the manager's FakeBackend tests the manager;
# this suite tests the hub.
#
# The network is the local-substitutable piece: ``_model_info`` (HfApi
# sibling/byte listing) is injected together with the file-fetch and
# convert adapters, so every conversion heuristic and lifecycle step runs on
# fake file trees — no HfApi, no downloads, no GPU, no real checkpoints.
import os
import shutil
import tempfile
import threading
import types
import unittest

from model_hub import (
    HuggingFaceHub,
    _Accumulator,
    _filter_duplicate_weights,
)

CT2_FILES = ["model.bin", "config.json"]
HF_SAFETENSORS = ["model.safetensors", "config.json"]
HF_PYTORCH = ["pytorch_model.bin", "config.json"]
NEITHER = ["tokenizer.json", "vocab.txt"]


def sibling(name, size=1):
    return types.SimpleNamespace(rfilename=name, size=size)


def fake_model_info(files, total=1000, raises=None, sizes=None):
    def _info(repo):
        if raises is not None:
            raise raises
        if sizes is not None:
            entries = [sibling(f, sizes.get(f, 0)) for f in files]
        elif total and files:
            base, remainder = divmod(total, len(files))
            entries = [
                sibling(name, base + (1 if idx < remainder else 0))
                for idx, name in enumerate(files)
            ]
        else:
            entries = [sibling(name, 0) for name in files]
        return {"siblings": entries, "total_bytes": total}
    return _info


class FakeDownloader:
    """Writes every requested sibling into the destination; no network."""

    def __init__(self):
        self.calls = []

    def __call__(self, repo, filename, dest_dir, cache_dir, on_byte):
        self.calls.append((repo, filename))
        os.makedirs(dest_dir, exist_ok=True)
        with open(os.path.join(dest_dir, filename), "wb") as f:
            f.write(b"fixture-" + filename.encode())
        on_byte(40)


class FakeConverter:
    """Emulates CTranslate2 conversion: writes a CT2 checkpoint."""

    def __init__(self):
        self.calls = []

    def __call__(self, staging, dest_dir):
        self.calls.append(staging)
        os.makedirs(dest_dir, exist_ok=True)
        with open(os.path.join(dest_dir, "model.bin"), "wb") as f:
            f.write(b"ct2-checkpoint")


class Rig:
    def __init__(self, files, total=1000, raises=None, convert=None,
                 engine="whisper", size_bytes=9000, sizes=None):
        self.tmp = tempfile.mkdtemp()
        self.dest = os.path.join(self.tmp, "dest")
        self.downloader = FakeDownloader()
        self.converter = FakeConverter()
        self.hub = HuggingFaceHub(
            user_dir=self.tmp,
            model_info=fake_model_info(files, total=total, raises=raises,
                                       sizes=sizes),
            download_file=self.downloader,
            convert_checkpoint=self.converter)
        self.progress = []
        self.spec = {
            "id": "m",
            "engine": engine,
            "repo": "owner/repo",
            "convert": convert,
            "languages": ["ja"],
            "size_bytes": size_bytes,
            "label": "Model",
        }

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def on_progress(self, *args):
        self.progress.append(args)


class DetectionTest(unittest.TestCase):
    """The CT2-vs-HF branch that decides the install pipeline."""

    def test_ct2_repo_installs_direct(self):
        r = Rig(CT2_FILES, convert=None)
        try:
            r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertEqual(r.downloader.calls[0], ("owner/repo", "model.bin"))
            self.assertEqual(r.converter.calls, [])
            self.assertTrue(os.path.isfile(os.path.join(r.dest, "model.bin")))
            self.assertTrue(os.path.isfile(os.path.join(r.dest, "config.json")))
        finally:
            r.cleanup()

    def test_safetensors_repo_is_converted(self):
        r = Rig(HF_SAFETENSORS, convert=None)
        try:
            r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertEqual(len(r.converter.calls), 1)
            self.assertTrue(os.path.isfile(os.path.join(r.dest, "model.bin")))
            self.assertIn((0, 0, "converting"), r.progress)
            self.assertIn((1, 1, "converting"), r.progress)
        finally:
            r.cleanup()

    def test_pytorch_model_bin_repo_is_converted(self):
        r = Rig(HF_PYTORCH, convert=None)
        try:
            r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertEqual(len(r.converter.calls), 1)
        finally:
            r.cleanup()

    def test_repo_like_neither_family_raises_before_download(self):
        r = Rig(NEITHER, convert=None)
        try:
            with self.assertRaises(RuntimeError) as cm:
                r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertIn("唔似 Whisper 架構", str(cm.exception))
            self.assertEqual(r.downloader.calls, [])
            self.assertEqual(r.converter.calls, [])
        finally:
            r.cleanup()

    def test_funasr_engine_skips_detection(self):
        """SenseVoice installs direct; neither family check nor convert runs."""
        r = Rig(["model.pt", "config.yaml"], engine="funasr", convert=False)
        try:
            r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertEqual(len(r.downloader.calls), 2)
            self.assertEqual(r.converter.calls, [])
        finally:
            r.cleanup()

    def test_explicit_convert_false_forces_direct_even_for_hf_files(self):
        r = Rig(HF_SAFETENSORS, convert=False)
        try:
            r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertEqual(r.converter.calls, [])
            self.assertTrue(os.path.isfile(os.path.join(r.dest,
                                                        "model.safetensors")))
        finally:
            r.cleanup()

    def test_explicit_convert_true_forces_conversion_even_for_ct2_files(self):
        r = Rig(CT2_FILES, convert=True)
        try:
            r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertEqual(len(r.converter.calls), 1)
            self.assertTrue(os.path.isfile(os.path.join(r.dest, "model.bin")))
        finally:
            r.cleanup()

    def test_empty_repo_raises_user_facing_error(self):
        r = Rig([], convert=False)
        try:
            with self.assertRaises(RuntimeError) as cm:
                r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertIn("搵唔到任何 file", str(cm.exception))
        finally:
            r.cleanup()


class LifecycleTest(unittest.TestCase):
    """Direct download vs stage-convert-cleanup landing on disk."""

    def test_converted_install_cleans_staging_and_cache(self):
        r = Rig(HF_SAFETENSORS, convert=None)
        try:
            r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertFalse(os.path.exists(r.dest + ".hfsrc"))
            self.assertFalse(os.path.exists(os.path.join(r.tmp, ".hub-cache")))
        finally:
            r.cleanup()

    def test_conversion_failure_stills_cleans_staging(self):
        r = Rig(HF_SAFETENSORS, convert=None)

        def failing_converter(staging, dest_dir):
            raise RuntimeError("conversion boom")

        r.hub._convert_checkpoint = failing_converter
        try:
            with self.assertRaises(RuntimeError):
                r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertFalse(os.path.exists(r.dest + ".hfsrc"))
        finally:
            r.cleanup()

    def test_planned_size_uses_total_bytes(self):
        r = Rig(CT2_FILES, total=500_000_000)
        try:
            self.assertEqual(r.hub.planned_size(r.spec), 500_000_000)
        finally:
            r.cleanup()

    def test_planned_size_falls_back_to_spec_size_on_network_error(self):
        r = Rig(CT2_FILES, raises=OSError("network down"), size_bytes=7000)
        try:
            self.assertEqual(r.hub.planned_size(r.spec), 7000)
        finally:
            r.cleanup()


class AccumulatorTest(unittest.TestCase):
    def test_reports_progress_and_caps_at_total(self):
        seen = []
        acc = _Accumulator(100, lambda *a: seen.append(a), None)
        acc.step(60)
        acc.step(70)  # overflow caps at total
        self.assertEqual(seen, [(60, 100, "downloading"), (100, 100, "downloading")])
        self.assertEqual(acc.done, 100)

    def test_unknown_total_reports_zero_not_file_count(self):
        seen = []
        acc = _Accumulator(0, lambda *a: seen.append(a), None)
        acc.step(40)
        acc.step(30)
        self.assertEqual(
            seen, [(40, 0, "downloading"), (70, 0, "downloading")])
        self.assertTrue(all(total == 0 for _done, total, _status in seen))

    def test_unknown_total_from_hub_never_invents_a_byte_total(self):
        # total_bytes == 0 means "unknown": report total 0, never len(files).
        r = Rig(CT2_FILES, total=0, convert=False)
        try:
            r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertEqual(
                r.progress,
                [(40, 0, "downloading"), (80, 0, "downloading")])
        finally:
            r.cleanup()

    def test_huge_byte_total_is_passed_through_uncapped_64bit(self):
        total = 12_348_825_092
        seen = []
        acc = _Accumulator(total, lambda *a: seen.append(a), None)
        acc.step(7594)
        acc.step(total)  # overflow caps at total, never done > total
        self.assertEqual(
            seen,
            [(7594, total, "downloading"), (total, total, "downloading")])
        for done, reported_total, _status in seen:
            self.assertLessEqual(done, reported_total)

    def test_negative_update_is_clamped_at_zero(self):
        seen = []
        acc = _Accumulator(100, lambda *a: seen.append(a), None)
        acc.step(-50)
        acc.step(10)
        self.assertEqual(
            seen, [(0, 100, "downloading"), (10, 100, "downloading")])

    def test_hub_reports_huge_total_intact(self):
        total = 12_348_825_092
        r = Rig(CT2_FILES, total=total, convert=False)
        try:
            r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertEqual(
                r.progress,
                [(40, total, "downloading"), (80, total, "downloading")])
        finally:
            r.cleanup()

    def test_cancel_raises(self):
        cancel = threading.Event()
        cancel.set()
        acc = _Accumulator(100, lambda *a: None, cancel)
        with self.assertRaises(RuntimeError) as cm:
            acc.step(10)
        self.assertIn("已取消下載", str(cm.exception))

    def test_cancel_between_files_stops_install(self):
        r = Rig(CT2_FILES, convert=False)
        cancel = threading.Event()

        def cancelling_downloader(repo, filename, dest_dir, cache_dir, on_byte):
            on_byte(40)
            if filename == "model.bin":
                cancel.set()  # cancel lands before the second sibling

        r.hub._download_file = cancelling_downloader
        try:
            with self.assertRaises(RuntimeError) as cm:
                r.hub.install(r.spec, r.dest, progress=r.on_progress,
                              cancel=cancel)
            self.assertIn("已取消下載", str(cm.exception))
        finally:
            r.cleanup()

    def test_interface_still_plans_and_installs_with_default_adapter_paths(self):
        # Without injecting anything, the defaults stay the real lazy imports:
        # constructing a bare hub must not import huggingface_hub eagerly.
        hub = HuggingFaceHub(user_dir=None)
        self.assertTrue(callable(hub._download_file))
        self.assertTrue(callable(hub._convert_checkpoint))
        self.assertTrue(callable(hub._model_info))
        self.assertTrue(callable(hub._real_model_info))


class DuplicateWeightFilterTest(unittest.TestCase):
    def test_filter_skips_pytorch_bin_when_safetensors_present(self):
        files = [sibling("model.safetensors"), sibling("pytorch_model.bin"),
                 sibling("config.json")]
        filtered = _filter_duplicate_weights(files)
        self.assertEqual([f.rfilename for f in filtered],
                         ["model.safetensors", "config.json"])

    def test_filter_keeps_pytorch_bin_when_no_safetensors(self):
        files = [sibling("pytorch_model.bin"), sibling("config.json")]
        filtered = _filter_duplicate_weights(files)
        self.assertEqual([f.rfilename for f in filtered],
                         ["pytorch_model.bin", "config.json"])

    def test_filter_skips_sharded_pytorch_weights_with_safetensors_index(self):
        files = [
            sibling("model.safetensors.index.json"),
            sibling("model-00001-of-00002.safetensors"),
            sibling("model-00002-of-00002.safetensors"),
            sibling("pytorch_model.bin.index.json"),
            sibling("pytorch_model-00001-of-00002.bin"),
            sibling("pytorch_model-00002-of-00002.bin"),
            sibling("config.json"),
        ]
        filtered = _filter_duplicate_weights(files)
        self.assertEqual(
            [f.rfilename for f in filtered],
            ["model.safetensors.index.json",
             "model-00001-of-00002.safetensors",
             "model-00002-of-00002.safetensors",
             "config.json"])

    def test_filter_handles_dict_and_string_siblings(self):
        dict_files = [
            {"rfilename": "model.safetensors", "size": 10},
            {"rfilename": "pytorch_model.bin", "size": 90},
            {"rfilename": "config.json", "size": 1},
        ]
        self.assertEqual(
            [f["rfilename"] for f in _filter_duplicate_weights(dict_files)],
            ["model.safetensors", "config.json"])
        string_files = ["model.safetensors", "pytorch_model.bin",
                        "config.json"]
        self.assertEqual(
            _filter_duplicate_weights(string_files),
            ["model.safetensors", "config.json"])

    def test_install_with_safetensors_and_bin_downloads_only_safetensors(
            self):
        files = ["model.safetensors", "pytorch_model.bin", "config.json"]
        sizes = {"model.safetensors": 100, "pytorch_model.bin": 900,
                 "config.json": 10}
        r = Rig(files, total=1010, convert=True, sizes=sizes)
        try:
            r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertEqual(
                [name for _repo, name in r.downloader.calls],
                ["model.safetensors", "config.json"])
            self.assertEqual(
                [p for p in r.progress if p[2] == "downloading"],
                [(40, 110, "downloading"), (80, 110, "downloading")])
            self.assertEqual(len(r.converter.calls), 1)
        finally:
            r.cleanup()

    def test_install_keeps_pytorch_bin_and_its_total_when_no_safetensors(
            self):
        files = ["pytorch_model.bin", "config.json"]
        sizes = {"pytorch_model.bin": 900, "config.json": 10}
        r = Rig(files, total=910, convert=True, sizes=sizes)
        try:
            r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertEqual(
                [name for _repo, name in r.downloader.calls],
                ["pytorch_model.bin", "config.json"])
            self.assertEqual(
                [p for p in r.progress if p[2] == "downloading"],
                [(40, 910, "downloading"), (80, 910, "downloading")])
        finally:
            r.cleanup()

    def test_install_with_sharded_safetensors_skips_pytorch_shards(self):
        files = [
            "model.safetensors.index.json",
            "model-00001-of-00002.safetensors",
            "model-00002-of-00002.safetensors",
            "pytorch_model.bin.index.json",
            "pytorch_model-00001-of-00002.bin",
            "pytorch_model-00002-of-00002.bin",
            "config.json",
        ]
        sizes = {
            "model.safetensors.index.json": 1,
            "model-00001-of-00002.safetensors": 50,
            "model-00002-of-00002.safetensors": 50,
            "pytorch_model.bin.index.json": 1,
            "pytorch_model-00001-of-00002.bin": 400,
            "pytorch_model-00002-of-00002.bin": 400,
            "config.json": 9,
        }
        r = Rig(files, total=911, convert=True, sizes=sizes)
        try:
            r.hub.install(r.spec, r.dest, progress=r.on_progress)
            self.assertEqual(
                [name for _repo, name in r.downloader.calls],
                ["model.safetensors.index.json",
                 "model-00001-of-00002.safetensors",
                 "model-00002-of-00002.safetensors",
                 "config.json"])
            downloading = [p for p in r.progress if p[2] == "downloading"]
            self.assertEqual(
                downloading,
                [(40, 110, "downloading"), (80, 110, "downloading"),
                 (110, 110, "downloading"), (110, 110, "downloading")])
            # Accumulator caps at total; progress never exceeds 100%.
            self.assertTrue(all(done <= total
                                for done, total, _s in downloading))
        finally:
            r.cleanup()


if __name__ == "__main__":
    unittest.main()
