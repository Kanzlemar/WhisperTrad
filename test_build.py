"""Tests for packaging/build.py safe out-of-repo output flags.

All tests use a fake runner and never invoke the real PyInstaller. The
negative test proves ``--distpath`` itself is never deleted (only its
``WhisperTrad`` child), and the preserve tests prove user data survives both
successful and failed builds.
"""
import importlib.util
import json
import os
import tempfile
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_SPEC = importlib.util.spec_from_file_location(
    "packaging_build", os.path.join(_HERE, "packaging", "build.py"))
build = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build)


def _make_fake_runner(calls, fail=False):
    """Fake runner that records calls and creates <distpath>/WhisperTrad."""
    def runner(cmd, cwd=None):
        calls.append((list(cmd), cwd))
        if fail and "PyInstaller" in cmd:
            raise RuntimeError("simulated PyInstaller failure")
        if "--distpath" in cmd:
            distpath = cmd[cmd.index("--distpath") + 1]
            os.makedirs(os.path.join(distpath, "WhisperTrad"), exist_ok=True)
    return runner


def _find_backup_dirs(distpath):
    return [name for name in os.listdir(distpath)
            if name.startswith(".whispertrad-backup-")]


class BuildMainTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.object(
            build.build_stamp, "write_stamp", return_value={"commit": "fake"})
        self.write_stamp = patcher.start()
        self.addCleanup(patcher.stop)

    def test_default_distpath_forwards_repo_dist_without_workpath(self):
        fake_repo = os.path.join(self.tmp, "repo")
        os.makedirs(fake_repo)
        calls = []
        with mock.patch.object(build, "REPO", fake_repo):
            build.main([], runner=_make_fake_runner(calls))
        cmd, cwd = calls[0]
        expected_dist = os.path.abspath(os.path.join(fake_repo, "dist"))
        self.assertEqual(cmd[cmd.index("--distpath") + 1], expected_dist)
        self.assertNotIn("--workpath", cmd)
        self.assertEqual(cwd, fake_repo)
        self.assertEqual(self.write_stamp.call_count, 1)

    def test_custom_distpath_and_workpath_keep_sibling_files(self):
        distpath = os.path.join(self.tmp, "out")
        workpath = os.path.join(self.tmp, "work")
        os.makedirs(distpath)
        sibling = os.path.join(distpath, "keep-me.txt")
        with open(sibling, "w", encoding="utf-8") as f:
            f.write("do not delete")
        calls = []
        build.main(
            ["--distpath", distpath, "--workpath", workpath],
            runner=_make_fake_runner(calls))
        cmd, _ = calls[0]
        self.assertEqual(
            cmd[cmd.index("--distpath") + 1], os.path.abspath(distpath))
        self.assertEqual(
            cmd[cmd.index("--workpath") + 1], os.path.abspath(workpath))
        self.assertTrue(os.path.isfile(sibling))
        with open(sibling, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "do not delete")

    def test_preserve_user_data_success_restores_and_cleans_backup(self):
        distpath = os.path.join(self.tmp, "out")
        out = os.path.join(distpath, "WhisperTrad")
        os.makedirs(os.path.join(out, "models", "foo"))
        with open(os.path.join(out, "models", "foo", "model.bin"),
                  "wb") as f:
            f.write(b"model-bytes")
        with open(os.path.join(out, "settings.json"), "w",
                  encoding="utf-8") as f:
            f.write('{"custom": true}')
        with open(os.path.join(out, "app.log"), "w", encoding="utf-8") as f:
            f.write("log line")
        calls = []
        build.main(["--distpath", distpath, "--preserve-user-data"],
                   runner=_make_fake_runner(calls))
        self.assertTrue(os.path.isfile(
            os.path.join(out, "models", "foo", "model.bin")))
        with open(os.path.join(out, "settings.json"), "r",
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"custom": true}')
        with open(os.path.join(out, "app.log"), "r",
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), "log line")
        self.assertEqual(_find_backup_dirs(distpath), [])

    def test_preserve_user_data_restores_when_build_fails(self):
        distpath = os.path.join(self.tmp, "out")
        out = os.path.join(distpath, "WhisperTrad")
        os.makedirs(os.path.join(out, "models", "foo"))
        with open(os.path.join(out, "models", "foo", "model.bin"),
                  "wb") as f:
            f.write(b"model-bytes")
        with open(os.path.join(out, "settings.json"), "w",
                  encoding="utf-8") as f:
            f.write('{"custom": true}')
        with open(os.path.join(out, "app.log"), "w", encoding="utf-8") as f:
            f.write("log line")
        calls = []
        with self.assertRaises(RuntimeError):
            build.main(["--distpath", distpath, "--preserve-user-data"],
                       runner=_make_fake_runner(calls, fail=True))
        self.assertTrue(os.path.isdir(out))
        self.assertTrue(os.path.isfile(
            os.path.join(out, "models", "foo", "model.bin")))
        with open(os.path.join(out, "settings.json"), "r",
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"custom": true}')
        with open(os.path.join(out, "app.log"), "r",
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), "log line")
        self.assertEqual(_find_backup_dirs(distpath), [])
        self.assertEqual(self.write_stamp.call_count, 0)

    def test_without_preserve_writes_factory_settings(self):
        distpath = os.path.join(self.tmp, "out")
        calls = []
        build.main(["--distpath", distpath],
                   runner=_make_fake_runner(calls))
        settings_path = os.path.join(distpath, "WhisperTrad", "settings.json")
        with open(settings_path, "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f), build.SETTINGS)

    def test_preserve_without_prior_settings_writes_factory_settings(self):
        distpath = os.path.join(self.tmp, "out")
        out = os.path.join(distpath, "WhisperTrad")
        os.makedirs(os.path.join(out, "models", "foo"))
        with open(os.path.join(out, "models", "foo", "model.bin"),
                  "wb") as f:
            f.write(b"model-bytes")
        with open(os.path.join(out, "app.log"), "w", encoding="utf-8") as f:
            f.write("log line")
        calls = []
        build.main(["--distpath", distpath, "--preserve-user-data"],
                   runner=_make_fake_runner(calls))
        settings_path = os.path.join(out, "settings.json")
        with open(settings_path, "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f), build.SETTINGS)
        self.assertTrue(os.path.isfile(
            os.path.join(out, "models", "foo", "model.bin")))
        with open(os.path.join(out, "app.log"), "r",
                  encoding="utf-8") as f:
            self.assertEqual(f.read(), "log line")
        self.assertEqual(_find_backup_dirs(distpath), [])


if __name__ == "__main__":
    unittest.main()
