"""Tests for the Slim uv runtime launcher and bundle builder.

Everything is mocked: no network, no real uv, no PyInstaller, no Qt rendering,
and no real icacls call.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from types import SimpleNamespace
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

_SPEC = importlib.util.spec_from_file_location(
    "slim_runtime", os.path.join(_HERE, "packaging", "slim_runtime.py"))
slim_runtime = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(slim_runtime)

_SPEC = importlib.util.spec_from_file_location(
    "build_slim", os.path.join(_HERE, "packaging", "build_slim.py"))
build_slim = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build_slim)


class FakeProcess:
    def __init__(self, lines, returncode=0):
        self.stdout = list(lines)
        self.returncode = returncode
        self.terminated = False
        self.killed = False
        self.wait_timeouts = []

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        self.wait_timeouts.append(timeout)
        if self.terminated or self.killed:
            return -1
        return self.returncode


class FakePopen:
    def __init__(self, rcs=None, lines=None, default_lines=("ok\n",)):
        self.rcs = list(rcs) if rcs is not None else []
        self.lines_list = list(lines) if lines is not None else []
        self.default_lines = list(default_lines)
        self.calls = []
        self.procs = []

    def __call__(self, cmd, **kwargs):
        idx = len(self.calls)
        self.calls.append((list(cmd), kwargs))
        rc = self.rcs[idx] if idx < len(self.rcs) else 0
        lines = (self.lines_list[idx]
                 if idx < len(self.lines_list) else self.default_lines)
        proc = FakeProcess(lines, rc)
        self.procs.append(proc)
        return proc


class RuntimePathsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name

    def test_runtime_paths_layout(self):
        exe_dir = os.path.join(self.tmp, "bundle")
        paths = slim_runtime.runtime_paths(exe_dir)
        self.assertIsInstance(paths, SimpleNamespace)
        self.assertEqual(paths.exe_dir, os.path.abspath(exe_dir))
        self.assertEqual(paths.uv_exe, os.path.join(exe_dir, "uv.exe"))
        self.assertEqual(paths.app_dir, os.path.join(exe_dir, "app"))
        self.assertEqual(paths.req_file,
                         os.path.join(exe_dir, "runtime-requirements.txt"))
        self.assertEqual(paths.settings_file,
                         os.path.join(exe_dir, "settings.json"))
        self.assertEqual(paths.runtime_dir,
                         os.path.join(exe_dir, "runtime"))
        self.assertEqual(paths.python_dir,
                         os.path.join(exe_dir, "runtime", "python"))
        self.assertEqual(paths.venv_dir,
                         os.path.join(exe_dir, "runtime", "venv"))
        self.assertEqual(
            paths.venv_python,
            os.path.join(exe_dir, "runtime", "venv", "Scripts",
                         "python.exe"))
        self.assertEqual(
            paths.venv_pythonw,
            os.path.join(exe_dir, "runtime", "venv", "Scripts",
                         "pythonw.exe"))
        self.assertEqual(paths.cache_dir,
                         os.path.join(exe_dir, "runtime", "cache"))
        self.assertEqual(
            paths.marker_file,
            os.path.join(exe_dir, "runtime", "runtime-ready.json"))
        self.assertEqual(paths.log_file,
                         os.path.join(exe_dir, "runtime", "bootstrap.log"))


class RuntimeReadyTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name

    def _make_bundle(self, name="bundle", req_content=b"numpy==1.0\n"):
        exe_dir = os.path.join(self.tmp, name)
        paths = slim_runtime.runtime_paths(exe_dir)
        os.makedirs(os.path.dirname(paths.venv_python), exist_ok=True)
        with open(paths.req_file, "wb") as f:
            f.write(req_content)
        with open(paths.venv_python, "wb") as f:
            f.write(b"python")
        with open(paths.venv_pythonw, "wb") as f:
            f.write(b"pythonw")
        return paths

    def _write_marker(self, paths, **overrides):
        data = {
            "schema": slim_runtime.SCHEMA_VERSION,
            "requirements_sha256": slim_runtime.requirements_sha256(
                paths.req_file),
            "python": "3.10",
        }
        data.update(overrides)
        with open(paths.marker_file, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def test_requirements_sha256_matches_bytes(self):
        path = os.path.join(self.tmp, "req.txt")
        with open(path, "wb") as f:
            f.write(b"hello\nworld\n")
        import hashlib
        expected = hashlib.sha256(b"hello\nworld\n").hexdigest()
        self.assertEqual(slim_runtime.requirements_sha256(path), expected)

    def test_ready_when_all_match(self):
        paths = self._make_bundle()
        slim_runtime.write_marker(
            paths, slim_runtime.requirements_sha256(paths.req_file))
        self.assertTrue(slim_runtime.is_runtime_ready(paths))

    def test_missing_venv_python_is_not_ready(self):
        paths = self._make_bundle()
        self._write_marker(paths)
        os.remove(paths.venv_python)
        self.assertFalse(slim_runtime.is_runtime_ready(paths))

    def test_missing_venv_pythonw_is_not_ready(self):
        paths = self._make_bundle()
        self._write_marker(paths)
        os.remove(paths.venv_pythonw)
        self.assertFalse(slim_runtime.is_runtime_ready(paths))

    def test_missing_marker_is_not_ready(self):
        paths = self._make_bundle()
        self.assertFalse(slim_runtime.is_runtime_ready(paths))

    def test_corrupt_json_is_not_ready(self):
        paths = self._make_bundle()
        with open(paths.marker_file, "w", encoding="utf-8") as f:
            f.write("{not valid json")
        self.assertFalse(slim_runtime.is_runtime_ready(paths))

    def test_non_dict_marker_is_not_ready(self):
        paths = self._make_bundle()
        with open(paths.marker_file, "w", encoding="utf-8") as f:
            f.write("[]")
        self.assertFalse(slim_runtime.is_runtime_ready(paths))

    def test_wrong_schema_is_not_ready(self):
        paths = self._make_bundle()
        self._write_marker(paths, schema=slim_runtime.SCHEMA_VERSION + 1)
        self.assertFalse(slim_runtime.is_runtime_ready(paths))

    def test_stale_requirements_sha_is_not_ready(self):
        paths = self._make_bundle()
        self._write_marker(paths, requirements_sha256="0" * 64)
        self.assertFalse(slim_runtime.is_runtime_ready(paths))

    def test_changed_requirements_file_invalidates_marker(self):
        paths = self._make_bundle()
        self._write_marker(paths)
        self.assertTrue(slim_runtime.is_runtime_ready(paths))
        with open(paths.req_file, "wb") as f:
            f.write(b"numpy==2.0\n")
        self.assertFalse(slim_runtime.is_runtime_ready(paths))

    def test_missing_requirements_file_is_not_ready(self):
        paths = self._make_bundle()
        self._write_marker(paths)
        os.remove(paths.req_file)
        self.assertFalse(slim_runtime.is_runtime_ready(paths))


class EnvironmentAndStepsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.paths = slim_runtime.runtime_paths(self._tmp.name)

    def test_uv_env_locks_runtime_dirs(self):
        base = {"KEEP_ME": "1", "UV_CACHE_DIR": "old", "PYTHONUTF8": "0"}
        env = slim_runtime.uv_env(self.paths, base_env=base)
        self.assertEqual(env["KEEP_ME"], "1")
        self.assertEqual(env["UV_PYTHON_INSTALL_DIR"], self.paths.python_dir)
        self.assertEqual(env["UV_CACHE_DIR"], self.paths.cache_dir)
        self.assertEqual(env["PYTHONUTF8"], "1")
        self.assertEqual(env["UV_NO_PROGRESS"], "1")
        self.assertEqual(base["UV_CACHE_DIR"], "old")
        self.assertEqual(base["PYTHONUTF8"], "0")

    def test_uv_env_defaults_to_os_environ(self):
        with mock.patch.dict(os.environ, {"SLIM_TEST_MARKER": "yes"}):
            env = slim_runtime.uv_env(self.paths)
        self.assertEqual(env["SLIM_TEST_MARKER"], "yes")
        self.assertEqual(env["UV_PYTHON_INSTALL_DIR"], self.paths.python_dir)

    def test_build_steps_has_four_ordered_steps(self):
        steps = slim_runtime.build_steps(self.paths)
        self.assertEqual(len(steps), 4)
        labels = [label for label, _ in steps]
        self.assertEqual(labels, [
            "下載 Python 3.10 執行環境…",
            "建立本地獨立環境…",
            "下載並安裝 AI 語音組件（PyTorch CUDA / FunASR / Whisper）…",
            "驗證 AI 語音組件…",
        ])
        self.assertEqual(steps[0][1], [
            self.paths.uv_exe, "python", "install", "3.10"])
        self.assertEqual(steps[1][1], [
            self.paths.uv_exe, "venv", self.paths.venv_dir,
            "--python", "3.10", "--clear"])
        self.assertEqual(steps[2][1], [
            self.paths.uv_exe, "pip", "install", "--python",
            self.paths.venv_python, "-r", self.paths.req_file,
            "--extra-index-url", "https://download.pytorch.org/whl/cu121",
            "--index-strategy", "unsafe-best-match"])
        self.assertIn("https://download.pytorch.org/whl/cu121", steps[2][1])
        self.assertIn(slim_runtime.PYTORCH_INDEX_URL, steps[2][1])
        self.assertEqual(steps[3][1], [
            self.paths.venv_python, "-c",
            slim_runtime.VERIFY_IMPORT_CODE])
        for module in ("torch", "torchaudio", "funasr", "faster_whisper",
                       "ctranslate2", "PySide6", "pystray", "sounddevice",
                       "opencc", "transformers", "tokenizers",
                       "safetensors"):
            self.assertIn(module, slim_runtime.VERIFY_IMPORT_CODE)
        self.assertIn("torch.__version__.startswith('2.5')",
                      slim_runtime.VERIFY_IMPORT_CODE)


class InstallRuntimeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name
        self.paths = slim_runtime.runtime_paths(self.tmp)
        with open(self.paths.uv_exe, "wb") as f:
            f.write(b"fake uv")
        with open(self.paths.req_file, "wb") as f:
            f.write(b"numpy==1.0\n")

    def _create_fake_venv(self):
        os.makedirs(os.path.dirname(self.paths.venv_python), exist_ok=True)
        with open(self.paths.venv_python, "wb") as f:
            f.write(b"python")
        with open(self.paths.venv_pythonw, "wb") as f:
            f.write(b"pythonw")

    def test_success_runs_four_steps_logs_and_writes_marker(self):
        self._create_fake_venv()
        stages = []
        logs = []
        lines = [
            ["downloading python\n"],
            ["creating venv\n"],
            ["installing torch\n", "done\n"],
            ["verify ok\n"],
        ]
        fake = FakePopen(rcs=[0, 0, 0, 0], lines=lines)
        slim_runtime.install_runtime(
            self.paths,
            on_stage=lambda *args: stages.append(args),
            on_log=logs.append,
            popen=fake,
        )

        self.assertEqual(len(fake.calls), 4)
        expected_steps = slim_runtime.build_steps(self.paths)
        for i, (cmd, kwargs) in enumerate(fake.calls):
            self.assertEqual(cmd, expected_steps[i][1])
            self.assertEqual(kwargs["creationflags"],
                             slim_runtime.CREATE_NO_WINDOW)
            self.assertEqual(kwargs["stdout"], subprocess.PIPE)
            self.assertEqual(kwargs["stderr"], subprocess.STDOUT)
            self.assertTrue(kwargs["text"])
            self.assertEqual(kwargs["encoding"], "utf-8")
            self.assertEqual(kwargs["errors"], "replace")
            self.assertEqual(kwargs["bufsize"], 1)
            env = kwargs["env"]
            self.assertEqual(env["UV_PYTHON_INSTALL_DIR"],
                             self.paths.python_dir)
            self.assertEqual(env["UV_CACHE_DIR"], self.paths.cache_dir)
            self.assertEqual(env["PYTHONUTF8"], "1")
            self.assertEqual(env["UV_NO_PROGRESS"], "1")

        self.assertEqual(stages, [
            (i + 1, 4, expected_steps[i][0]) for i in range(4)])
        self.assertEqual(logs, [
            "downloading python", "creating venv", "installing torch",
            "done", "verify ok"])

        self.assertTrue(os.path.isfile(self.paths.log_file))
        with open(self.paths.log_file, "r", encoding="utf-8") as f:
            log_text = f.read()
        self.assertRegex(
            log_text, re.compile(r"\[\d{4}-\d{2}-\d{2} "
                                 r"\d{2}:\d{2}:\d{2}\]"))
        for label, _ in expected_steps:
            self.assertIn(label, log_text)
        for line in logs:
            self.assertIn(line, log_text)

        self.assertTrue(os.path.isfile(self.paths.marker_file))
        with open(self.paths.marker_file, "r", encoding="utf-8") as f:
            marker = json.load(f)
        self.assertEqual(marker, {
            "schema": slim_runtime.SCHEMA_VERSION,
            "requirements_sha256": slim_runtime.requirements_sha256(
                self.paths.req_file),
            "python": "3.10",
        })
        leftovers = [name for name in os.listdir(self.paths.runtime_dir)
                     if name.startswith(".runtime-ready-")]
        self.assertEqual(leftovers, [])
        self.assertTrue(slim_runtime.is_runtime_ready(self.paths))

    def test_failed_step_raises_and_does_not_write_marker(self):
        fake = FakePopen(rcs=[0, 1])
        with self.assertRaises(RuntimeError) as raised:
            slim_runtime.install_runtime(self.paths, popen=fake)
        message = str(raised.exception)
        self.assertIn("建立本地獨立環境…", message)
        self.assertIn("exit=1", message)
        self.assertEqual(len(fake.calls), 2)
        self.assertFalse(os.path.exists(self.paths.marker_file))
        self.assertTrue(os.path.isfile(self.paths.log_file))

    def test_cancel_terminates_process_and_does_not_write_marker(self):
        cancel_event = threading.Event()

        def on_log(line):
            if line == "starting":
                cancel_event.set()

        fake = FakePopen(lines=[["starting\n", "never\n"]])
        with self.assertRaises(RuntimeError) as raised:
            slim_runtime.install_runtime(
                self.paths, on_log=on_log, cancel_event=cancel_event,
                popen=fake)
        self.assertEqual(str(raised.exception), "已取消安裝")
        self.assertEqual(len(fake.calls), 1)
        self.assertTrue(fake.procs[0].terminated)
        self.assertIn(3, fake.procs[0].wait_timeouts)
        self.assertFalse(os.path.exists(self.paths.marker_file))

    def test_cancel_before_start_raises_without_writing_marker(self):
        cancel_event = threading.Event()
        cancel_event.set()
        fake = FakePopen()
        with self.assertRaises(RuntimeError) as raised:
            slim_runtime.install_runtime(
                self.paths, cancel_event=cancel_event, popen=fake)
        self.assertEqual(str(raised.exception), "已取消安裝")
        self.assertEqual(fake.calls, [])
        self.assertFalse(os.path.exists(self.paths.marker_file))

    def test_missing_uv_raises_without_marker(self):
        os.remove(self.paths.uv_exe)
        fake = FakePopen()
        with self.assertRaises(RuntimeError):
            slim_runtime.install_runtime(self.paths, popen=fake)
        self.assertEqual(fake.calls, [])
        self.assertFalse(os.path.exists(self.paths.marker_file))

    def test_missing_requirements_raises_without_marker(self):
        os.remove(self.paths.req_file)
        fake = FakePopen()
        with self.assertRaises(RuntimeError):
            slim_runtime.install_runtime(self.paths, popen=fake)
        self.assertEqual(fake.calls, [])
        self.assertFalse(os.path.exists(self.paths.marker_file))


class LaunchAppTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.paths = slim_runtime.runtime_paths(self._tmp.name)

    def test_launch_app_env_and_flags(self):
        calls = []
        sentinel = object()

        def fake_popen(cmd, **kwargs):
            calls.append((list(cmd), kwargs))
            return sentinel

        launcher = os.path.join(self._tmp.name, "sub", "..", "WhisperTrad.exe")
        with mock.patch.dict(os.environ, {
                "WHISPERTRAD_USER_ROOT": "old-root",
                "WHISPERTRAD_LAUNCHER_EXE": "old-launcher",
                "PYTHONUTF8": "0"}):
            result = slim_runtime.launch_app(
                self.paths, popen=fake_popen, launcher_exe=launcher)

        self.assertIs(result, sentinel)
        self.assertEqual(len(calls), 1)
        cmd, kwargs = calls[0]
        self.assertEqual(cmd, [
            self.paths.venv_pythonw,
            os.path.join(self.paths.app_dir, "whispertrad.py"),
        ])
        self.assertEqual(kwargs["cwd"], self.paths.exe_dir)
        env = kwargs["env"]
        self.assertEqual(env["WHISPERTRAD_USER_ROOT"],
                         os.path.abspath(self.paths.exe_dir))
        self.assertEqual(env["WHISPERTRAD_LAUNCHER_EXE"],
                         os.path.abspath(launcher))
        self.assertEqual(env["PYTHONUTF8"], "1")
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
        self.assertTrue(kwargs["close_fds"])
        flags = kwargs["creationflags"]
        self.assertTrue(flags & slim_runtime.CREATE_NO_WINDOW)
        self.assertTrue(
            flags & getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        detached = getattr(subprocess, "DETACHED_PROCESS", 0)
        if detached:
            self.assertFalse(flags & detached)

    def test_launch_app_default_launcher_non_frozen(self):
        calls = []

        def fake_popen(cmd, **kwargs):
            calls.append((list(cmd), kwargs))

        with mock.patch.object(sys, "frozen", False, create=True):
            slim_runtime.launch_app(self.paths, popen=fake_popen)
        env = calls[0][1]["env"]
        self.assertEqual(
            env["WHISPERTRAD_LAUNCHER_EXE"],
            os.path.abspath(os.path.join(self.paths.exe_dir,
                                         "WhisperTrad.exe")))

    def test_launch_app_default_launcher_frozen(self):
        calls = []

        def fake_popen(cmd, **kwargs):
            calls.append((list(cmd), kwargs))

        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "executable",
                                  os.path.join(self._tmp.name, "WhisperTrad.exe")):
            slim_runtime.launch_app(self.paths, popen=fake_popen)
        env = calls[0][1]["env"]
        self.assertEqual(
            env["WHISPERTRAD_LAUNCHER_EXE"],
            os.path.abspath(os.path.join(self._tmp.name, "WhisperTrad.exe")))


class DiskSpaceCheckTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name

    def test_enough_space(self):
        usage = SimpleNamespace(free=int(9 * 1024 ** 3))
        with mock.patch.object(slim_runtime.shutil, "disk_usage",
                               return_value=usage):
            ok, free_gb = slim_runtime.disk_space_check(self.tmp, min_gb=8.0)
        self.assertTrue(ok)
        self.assertAlmostEqual(free_gb, 9.0, places=3)

    def test_not_enough_space(self):
        usage = SimpleNamespace(free=int(4 * 1024 ** 3))
        with mock.patch.object(slim_runtime.shutil, "disk_usage",
                               return_value=usage):
            ok, free_gb = slim_runtime.disk_space_check(self.tmp, min_gb=8.0)
        self.assertFalse(ok)
        self.assertAlmostEqual(free_gb, 4.0, places=3)

    def test_missing_dir_uses_existing_parent(self):
        missing = os.path.join(self.tmp, "not", "yet", "created")
        usage = SimpleNamespace(free=int(10 * 1024 ** 3))
        with mock.patch.object(slim_runtime.shutil, "disk_usage",
                               return_value=usage) as mocked:
            ok, free_gb = slim_runtime.disk_space_check(missing)
        mocked.assert_called_once_with(os.path.abspath(self.tmp))
        self.assertTrue(ok)
        self.assertAlmostEqual(free_gb, 10.0, places=3)

    def test_error_returns_false(self):
        with mock.patch.object(slim_runtime.shutil, "disk_usage",
                               side_effect=OSError("boom")):
            self.assertEqual(
                slim_runtime.disk_space_check(self.tmp), (False, 0.0))


class VerifySlimBundleTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name
        patcher = mock.patch.object(
            build_slim.verify_bundle, "check_integrity_label",
            return_value=(True, "integrity OK"))
        self.integrity = patcher.start()
        self.addCleanup(patcher.stop)

    def _make_bundle(self, name="slim"):
        out = os.path.join(self.tmp, name)
        for rel in build_slim.REQUIRED_FILES:
            full = os.path.join(out, rel)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as f:
                f.write(b"x")
        internal = os.path.join(out, "_internal")
        os.makedirs(os.path.join(internal, "PySide6"), exist_ok=True)
        with open(os.path.join(internal, "PySide6", "QtWidgets.pyd"),
                  "wb") as f:
            f.write(b"pyd")
        return out

    def test_clean_bundle_passes(self):
        out = self._make_bundle()
        self.assertTrue(build_slim.verify_slim_bundle(out))
        self.integrity.assert_called_once_with(
            os.path.join(out, "WhisperTrad.exe"))

    def test_internal_torch_dir_fails(self):
        out = self._make_bundle()
        os.makedirs(os.path.join(out, "_internal", "torch"))
        with self.assertRaises((AssertionError, RuntimeError)):
            build_slim.verify_slim_bundle(out)

    def test_internal_forbidden_dir_is_case_insensitive(self):
        out = self._make_bundle()
        os.makedirs(os.path.join(out, "_internal", "NVIDIA"))
        with self.assertRaises((AssertionError, RuntimeError)):
            build_slim.verify_slim_bundle(out)

    def test_internal_nested_forbidden_dir_fails(self):
        out = self._make_bundle()
        os.makedirs(os.path.join(out, "_internal", "nested", "model"))
        with self.assertRaises((AssertionError, RuntimeError)):
            build_slim.verify_slim_bundle(out)

    def test_app_test_file_fails(self):
        out = self._make_bundle()
        with open(os.path.join(out, "app", "test_foo.py"), "w",
                  encoding="utf-8") as f:
            f.write("# test\n")
        with self.assertRaises((AssertionError, RuntimeError)):
            build_slim.verify_slim_bundle(out)

    def test_app_settings_json_fails(self):
        out = self._make_bundle()
        with open(os.path.join(out, "app", "settings.json"), "w",
                  encoding="utf-8") as f:
            f.write("{}")
        with self.assertRaises((AssertionError, RuntimeError)):
            build_slim.verify_slim_bundle(out)

    def test_missing_uv_exe_fails(self):
        out = self._make_bundle()
        os.remove(os.path.join(out, "uv.exe"))
        with self.assertRaises((AssertionError, RuntimeError)):
            build_slim.verify_slim_bundle(out)

    def test_integrity_failure_fails(self):
        out = self._make_bundle()
        self.integrity.return_value = (False, "LOW INTEGRITY")
        with self.assertRaises((AssertionError, RuntimeError)):
            build_slim.verify_slim_bundle(out)

    def test_main_builds_clean_layout_and_zip(self):
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(repo, "packaging"))
        os.makedirs(os.path.join(repo, "assets"))
        with open(os.path.join(repo, "packaging",
                               "runtime-requirements.txt"), "w",
                  encoding="utf-8") as f:
            f.write("numpy==1.0\n")
        with open(os.path.join(repo, "assets", "whispertrad.ico"), "wb") as f:
            f.write(b"ico")
        for name in ("whispertrad.py", "settings_gui.py", "helper.py",
                     "test_ignore.py"):
            with open(os.path.join(repo, name), "w", encoding="utf-8") as f:
                f.write("# %s\n" % name)
        uv = os.path.join(self.tmp, "tools", "uv.exe")
        os.makedirs(os.path.dirname(uv))
        with open(uv, "wb") as f:
            f.write(b"uv")
        dist = os.path.join(self.tmp, "dist")
        os.makedirs(os.path.join(dist, "WhisperTrad", "old"))
        sibling = os.path.join(dist, "keep.txt")
        with open(sibling, "w", encoding="utf-8") as f:
            f.write("keep")
        workpath = os.path.join(self.tmp, "work")
        zip_path = os.path.join(self.tmp, "WhisperTrad-slim.zip")
        calls = []

        def fake_runner(cmd, **kwargs):
            calls.append((list(cmd), kwargs))
            out = os.path.join(cmd[cmd.index("--distpath") + 1],
                               "WhisperTrad")
            os.makedirs(os.path.join(out, "_internal", "PySide6"),
                        exist_ok=True)
            with open(os.path.join(out, "WhisperTrad.exe"), "wb") as f:
                f.write(b"MZ")

        def fake_write_stamp(path, *args, **kwargs):
            stamp_path = (os.path.join(path, "build.json")
                          if os.path.isdir(path) else path)
            with open(stamp_path, "w", encoding="utf-8") as f:
                json.dump({"commit": "fake"}, f)
            return {"commit": "fake"}

        with mock.patch.object(build_slim, "REPO", repo), \
                mock.patch.object(build_slim.build_stamp, "write_stamp",
                                  side_effect=fake_write_stamp), \
                contextlib.redirect_stdout(io.StringIO()):
            build_slim.main(
                ["--distpath", dist, "--workpath", workpath,
                 "--uv-exe", uv, "--zip", zip_path],
                runner=fake_runner)

        self.assertEqual(len(calls), 1)
        cmd, kwargs = calls[0]
        self.assertIn("packaging/WhisperTradSlim.spec", cmd)
        self.assertEqual(cmd[cmd.index("--distpath") + 1], dist)
        self.assertEqual(cmd[cmd.index("--workpath") + 1], workpath)
        self.assertEqual(kwargs["creationflags"], build_slim.CREATE_NO_WINDOW)
        self.assertTrue(kwargs["check"])
        self.assertEqual(kwargs["cwd"], repo)
        self.assertTrue(os.path.isfile(sibling))

        out = os.path.join(dist, "WhisperTrad")
        self.assertFalse(os.path.exists(os.path.join(out, "old")))
        self.assertTrue(os.path.isfile(os.path.join(out, "uv.exe")))
        self.assertTrue(os.path.isfile(
            os.path.join(out, "runtime-requirements.txt")))
        self.assertTrue(os.path.isfile(
            os.path.join(out, "app", "whispertrad.py")))
        self.assertTrue(os.path.isfile(
            os.path.join(out, "app", "settings_gui.py")))
        self.assertTrue(os.path.isfile(
            os.path.join(out, "app", "helper.py")))
        self.assertFalse(os.path.exists(
            os.path.join(out, "app", "test_ignore.py")))
        self.assertTrue(os.path.isfile(
            os.path.join(out, "app", "assets", "whispertrad.ico")))
        with open(os.path.join(out, "settings.json"), "r",
                  encoding="utf-8") as f:
            settings = json.load(f)
        self.assertEqual(settings, build_slim.SETTINGS)
        self.assertFalse(settings["general"]["onboarding_completed"])
        self.assertTrue(os.path.isfile(os.path.join(out, "build.json")))

        with zipfile.ZipFile(zip_path, "r") as zf:
            names = set(zf.namelist())
        self.assertIn("WhisperTrad/WhisperTrad.exe", names)
        self.assertIn("WhisperTrad/uv.exe", names)
        self.assertIn("WhisperTrad/app/whispertrad.py", names)
        self.assertFalse(any("test_ignore.py" in name for name in names))

    def test_main_rejects_missing_uv(self):
        with self.assertRaises(SystemExit):
            build_slim.main(
                ["--uv-exe", os.path.join(self.tmp, "missing-uv.exe")])


if __name__ == "__main__":
    unittest.main()
