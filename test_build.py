"""Tests for packaging/build.py safe out-of-repo output flags.

All tests use a fake runner and never invoke the real PyInstaller. The
negative test proves ``--distpath`` itself is never deleted (only its
``WhisperTrad`` child), and the preserve tests prove user data survives both
successful and failed builds.
"""
import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
import zipfile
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
            out = os.path.join(distpath, "WhisperTrad")
            os.makedirs(out, exist_ok=True)
            with open(os.path.join(out, "WhisperTrad.exe"), "wb") as f:
                f.write(b"MZ fake exe")
    return runner


def _find_backup_dirs(distpath):
    return [name for name in os.listdir(distpath)
            if name.startswith(".whispertrad-backup-")]


class BuildMainTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.addCleanup(self._tmp.cleanup)

        def fake_write_stamp(path, *args, **kwargs):
            stamp_path = (os.path.join(path, "build.json")
                          if os.path.isdir(path) else path)
            with open(stamp_path, "w", encoding="utf-8") as f:
                json.dump({"commit": "fake"}, f)
            return {"commit": "fake"}

        patcher = mock.patch.object(
            build.build_stamp, "write_stamp", side_effect=fake_write_stamp)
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
            written = json.load(f)
        self.assertEqual(written, build.SETTINGS)
        self.assertEqual(written["general"], {
            "start_at_login": False,
            "onboarding_completed": False,
        })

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

    def test_zip_flag_creates_clean_archive_with_posix_paths(self):
        distpath = os.path.join(self.tmp, "out")
        zip_path = os.path.join(self.tmp, "release", "WhisperTrad.zip")
        calls = []
        base_runner = _make_fake_runner(calls)

        def runner(cmd, cwd=None):
            base_runner(cmd, cwd)
            if "--distpath" in cmd:
                out = os.path.join(distpath, "WhisperTrad")
                os.makedirs(os.path.join(out, "_internal"), exist_ok=True)
                with open(os.path.join(out, "_internal", "runtime.bin"),
                          "wb") as f:
                    f.write(b"runtime")
                with open(os.path.join(out, "tmp12345.ico"), "wb") as f:
                    f.write(b"tmp icon")
                with open(os.path.join(out, "TMP999.ICO"), "wb") as f:
                    f.write(b"tmp icon upper")

        stdout = io.StringIO()
        with mock.patch.object(
                build.zipfile, "ZipFile",
                wraps=zipfile.ZipFile) as zipfile_mock:
            with contextlib.redirect_stdout(stdout):
                build.main(
                    ["--distpath", distpath, "--zip", zip_path],
                    runner=runner)

        self.assertTrue(os.path.isfile(zip_path))
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
        self.assertIn("WhisperTrad/WhisperTrad.exe", names)
        self.assertIn("WhisperTrad/settings.json", names)
        self.assertIn("WhisperTrad/build.json", names)
        self.assertIn("WhisperTrad/_internal/runtime.bin", names)
        self.assertNotIn("WhisperTrad/tmp12345.ico", names)
        self.assertNotIn("WhisperTrad/TMP999.ICO", names)
        self.assertTrue(all("\\" not in name for name in names))
        self.assertTrue(all(name.startswith("WhisperTrad/")
                            for name in names))
        write_call = zipfile_mock.call_args_list[0]
        self.assertEqual(write_call.args[1], "w")
        self.assertEqual(
            write_call.kwargs["compression"], zipfile.ZIP_DEFLATED)
        self.assertIs(write_call.kwargs["allowZip64"], True)
        self.assertEqual(write_call.kwargs["compresslevel"], 1)
        output = stdout.getvalue()
        self.assertIn("zip: 4 files", output)
        self.assertIn(os.path.abspath(zip_path), output)

    def test_zip_with_preserve_user_data_fails_before_touching_dirs(self):
        distpath = os.path.join(self.tmp, "out")
        out = os.path.join(distpath, "WhisperTrad")
        os.makedirs(out)
        existing = os.path.join(out, "existing.txt")
        with open(existing, "w", encoding="utf-8") as f:
            f.write("keep me")
        zip_path = os.path.join(self.tmp, "release.zip")
        calls = []
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as raised:
                build.main(
                    ["--distpath", distpath, "--zip", zip_path,
                     "--preserve-user-data"],
                    runner=_make_fake_runner(calls))
        self.assertEqual(raised.exception.code, 2)
        self.assertTrue(os.path.isfile(existing))
        with open(existing, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "keep me")
        self.assertFalse(os.path.exists(zip_path))
        self.assertEqual(_find_backup_dirs(distpath), [])
        self.assertEqual(calls, [])
        self.assertEqual(self.write_stamp.call_count, 0)
        self.assertIn(
            "--zip cannot be combined with --preserve-user-data",
            stderr.getvalue())

    def test_compresslevel_flag_is_forwarded_to_zip_bundle(self):
        distpath = os.path.join(self.tmp, "out")
        zip_path = os.path.join(self.tmp, "release", "WhisperTrad.zip")
        calls = []
        stdout = io.StringIO()
        with mock.patch.object(
                build, "zip_bundle", return_value=(1, 1)) as zip_mock:
            with contextlib.redirect_stdout(stdout):
                build.main(
                    ["--distpath", distpath, "--zip", zip_path,
                     "--compresslevel", "9"],
                    runner=_make_fake_runner(calls))
        self.assertEqual(zip_mock.call_args.kwargs["compresslevel"], 9)

    def test_invalid_compresslevel_is_rejected_by_argparse(self):
        distpath = os.path.join(self.tmp, "out")
        for bad in ("10", "-1"):
            with self.subTest(value=bad):
                calls = []
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    with self.assertRaises(SystemExit) as raised:
                        build.main(
                            ["--distpath", distpath,
                             "--compresslevel", bad],
                            runner=_make_fake_runner(calls))
                self.assertEqual(raised.exception.code, 2)
                self.assertEqual(calls, [])
                self.assertIn("--compresslevel", stderr.getvalue())


class ZipBundleTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        self.bundle = os.path.join(self.tmp, "WhisperTrad")
        os.makedirs(self.bundle)
        self.zip_path = os.path.join(self.tmp, "release", "WhisperTrad.zip")

    def _write(self, relpath, content=b"x"):
        path = os.path.join(self.bundle, relpath)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "wb") as f:
            f.write(content)
        return path

    def _make_required_files(self, include_exe=True):
        if include_exe:
            self._write("WhisperTrad.exe", b"MZ fake exe")
        self._write("settings.json", b"{}")
        self._write("build.json", b'{"commit": "fake"}')

    def test_zip_bundle_returns_file_count_and_size(self):
        self._make_required_files()
        self._write(os.path.join("_internal", "runtime.bin"), b"runtime")
        file_count, size_bytes = build.zip_bundle(self.bundle, self.zip_path)
        self.assertEqual(file_count, 4)
        self.assertEqual(size_bytes, os.path.getsize(self.zip_path))
        with zipfile.ZipFile(self.zip_path, "r") as zf:
            self.assertEqual(file_count, len(zf.namelist()))

    def test_zip_bundle_supports_compresslevel(self):
        self._make_required_files()
        self._write(os.path.join("_internal", "runtime.bin"), b"runtime")
        with mock.patch.object(
                build.zipfile, "ZipFile",
                wraps=zipfile.ZipFile) as zipfile_mock:
            build.zip_bundle(self.bundle, self.zip_path, compresslevel=9)
        write_call = zipfile_mock.call_args_list[0]
        self.assertEqual(write_call.kwargs["compresslevel"], 9)
        with zipfile.ZipFile(self.zip_path, "r") as zf:
            self.assertIn("WhisperTrad/WhisperTrad.exe", zf.namelist())

    def test_zip_bundle_defaults_to_compresslevel_one(self):
        self._make_required_files()
        with mock.patch.object(
                build.zipfile, "ZipFile",
                wraps=zipfile.ZipFile) as zipfile_mock:
            build.zip_bundle(self.bundle, self.zip_path)
        write_call = zipfile_mock.call_args_list[0]
        self.assertEqual(write_call.kwargs["compresslevel"], 1)

    def test_zip_bundle_refuses_models_directory(self):
        self._make_required_files()
        os.makedirs(os.path.join(self.bundle, "models", "sensevoice"))
        with self.assertRaises(SystemExit) as raised:
            build.zip_bundle(self.bundle, self.zip_path)
        self.assertIn("models", str(raised.exception))
        self.assertFalse(os.path.exists(self.zip_path))

    def test_zip_bundle_refuses_app_log(self):
        self._make_required_files()
        self._write("app.log", b"log line")
        with self.assertRaises(SystemExit) as raised:
            build.zip_bundle(self.bundle, self.zip_path)
        self.assertIn("app.log", str(raised.exception))
        self.assertFalse(os.path.exists(self.zip_path))

    def test_zip_bundle_fails_loudly_when_exe_missing(self):
        self._make_required_files(include_exe=False)
        with self.assertRaises(SystemExit) as raised:
            build.zip_bundle(self.bundle, self.zip_path)
        self.assertIn("WhisperTrad/WhisperTrad.exe", str(raised.exception))
        self.assertFalse(os.path.exists(self.zip_path))


if __name__ == "__main__":
    unittest.main()
