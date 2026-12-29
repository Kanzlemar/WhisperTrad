# test_gpu_info.py - the GPU 分析 probe. Pure unittest: the nvidia-smi runner
# and the ctranslate2 CUDA probe are injected, so no real GPU is touched.
import subprocess
import types
import unittest

import gpu_info


def _ok(stdout):
    return types.SimpleNamespace(returncode=0, stdout=stdout, stderr="")


def _cuda(count=1, types=("int8_float16", "float16")):
    return lambda: (count, list(types))


class ProbeTest(unittest.TestCase):
    def test_parses_name_total_and_free(self):
        snap = gpu_info.probe(
            runner=lambda: _ok("NVIDIA GeForce RTX 3080, 10240, 5215\n"),
            cuda_probe=_cuda())
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["name"], "NVIDIA GeForce RTX 3080")
        self.assertEqual(snap["total_mib"], 10240)
        self.assertEqual(snap["free_mib"], 5215)
        self.assertEqual(snap["error"], "")
        self.assertTrue(snap["cuda_usable"])
        self.assertEqual(snap["compute_types"], ["int8_float16", "float16"])
        self.assertEqual(snap["cuda_reason"], "")

    def test_first_gpu_row_wins(self):
        snap = gpu_info.probe(
            runner=lambda: _ok("GPU A, 8192, 1000\nGPU B, 24576, 20000\n"),
            cuda_probe=_cuda())
        self.assertEqual(snap["name"], "GPU A")
        self.assertEqual(snap["total_mib"], 8192)
        self.assertEqual(snap["free_mib"], 1000)

    def test_unparsable_gpu_zero_does_not_fall_through_to_gpu_one(self):
        snap = gpu_info.probe(
            runner=lambda: _ok("GPU 0, N/A, N/A\nGPU B, 24576, 20000\n"),
            cuda_probe=_cuda())
        self.assertFalse(snap["ok"])
        self.assertIsNone(snap["total_mib"])
        self.assertTrue(snap["error"])

    def test_missing_nvidia_smi_is_reported_not_raised(self):
        def boom():
            raise FileNotFoundError("nvidia-smi")

        snap = gpu_info.probe(runner=boom, cuda_probe=_cuda())
        self.assertFalse(snap["ok"])
        self.assertIn("nvidia-smi", snap["error"])
        self.assertIsNone(snap["total_mib"])
        # ctranslate2 can still say CUDA is usable without nvidia-smi's numbers
        self.assertTrue(snap["cuda_usable"])

    def test_timeout_is_reported(self):
        def boom():
            raise subprocess.TimeoutExpired("nvidia-smi", 5)

        snap = gpu_info.probe(runner=boom, cuda_probe=_cuda())
        self.assertFalse(snap["ok"])
        self.assertIn("逾時", snap["error"])

    def test_non_zero_exit_uses_stderr(self):
        snap = gpu_info.probe(
            runner=lambda: types.SimpleNamespace(
                returncode=9, stdout="", stderr="driver query failed"),
            cuda_probe=_cuda())
        self.assertFalse(snap["ok"])
        self.assertEqual(snap["error"], "driver query failed")

    def test_unparsable_output_is_reported(self):
        snap = gpu_info.probe(runner=lambda: _ok("not a gpu row\n"),
                              cuda_probe=_cuda())
        self.assertFalse(snap["ok"])
        self.assertTrue(snap["error"])

    def test_no_cuda_device_means_unusable_with_a_reason(self):
        snap = gpu_info.probe(runner=lambda: _ok("RTX 3080, 10240, 5215\n"),
                              cuda_probe=_cuda(count=0, types=[]))
        self.assertTrue(snap["ok"])
        self.assertFalse(snap["cuda_usable"])
        self.assertIn("CUDA", snap["cuda_reason"])
        self.assertEqual(snap["compute_types"], [])

    def test_negative_cuda_device_count_means_unusable(self):
        snap = gpu_info.probe(runner=lambda: _ok("RTX 3080, 10240, 5215\n"),
                              cuda_probe=_cuda(count=-1, types=["float16"]))
        self.assertFalse(snap["cuda_usable"])
        self.assertIn("CUDA", snap["cuda_reason"])

    def test_run_smi_sets_create_no_window_on_windows(self):
        flag = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if not flag:
            self.skipTest("CREATE_NO_WINDOW not defined on this platform")
        from unittest import mock
        with mock.patch.object(gpu_info.subprocess, "run",
                               return_value=_ok("RTX 3080, 10240, 5215\n")) as m:
            gpu_info._run_smi()
        self.assertEqual(m.call_args.kwargs.get("creationflags"), flag)

    def test_cuda_probe_exception_means_unusable_with_a_reason(self):
        def boom():
            raise RuntimeError("ctranslate2 missing")

        snap = gpu_info.probe(runner=lambda: _ok("RTX 3080, 10240, 5215\n"),
                              cuda_probe=boom)
        self.assertTrue(snap["ok"])
        self.assertFalse(snap["cuda_usable"])
        self.assertIn("ctranslate2", snap["cuda_reason"])

    def test_missing_ctranslate2_reports_engine_not_installed(self):
        def missing():
            raise ModuleNotFoundError("No module named 'ctranslate2'")

        snap = gpu_info.probe(runner=lambda: _ok("RTX 3080, 10240, 5215\n"),
                              cuda_probe=missing)
        self.assertTrue(snap["ok"])
        self.assertFalse(snap["cuda_usable"])
        self.assertIn("未安裝 AI 引擎", snap["cuda_reason"])
        self.assertNotIn("ctranslate2", snap["cuda_reason"])

    def test_missing_torch_import_error_reports_engine_not_installed(self):
        def missing():
            raise ImportError("No module named 'torch'")

        snap = gpu_info.probe(runner=lambda: _ok("RTX 3080, 10240, 5215\n"),
                              cuda_probe=missing)
        self.assertTrue(snap["ok"])
        self.assertFalse(snap["cuda_usable"])
        self.assertIn("未安裝 AI 引擎", snap["cuda_reason"])

    def test_snapshot_always_has_every_key(self):
        snap = gpu_info.probe(runner=lambda: _ok(""), cuda_probe=_cuda(count=0))
        self.assertEqual(
            set(snap),
            {"ok", "name", "total_mib", "free_mib", "cuda_usable",
             "cuda_reason", "compute_types", "error"})


if __name__ == "__main__":
    unittest.main()
