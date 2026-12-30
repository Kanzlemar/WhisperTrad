import unittest
from unittest import mock
import tools.bench_models as bm

class BenchModelsVramTest(unittest.TestCase):
    @mock.patch("tools.bench_models.subprocess.run")
    def test_vram_mb_calculation(self, mock_run):
        # Mock nvidia-smi returning memory values
        mock_proc = mock.Mock()
        mock_proc.returncode = 0
        mock_proc.stdout = "1500\n"
        mock_run.return_value = mock_proc

        bm._baseline_mib = 500
        bm._current_sampler = None
        val = bm._vram_mb()
        self.assertEqual(val, 1000)

    @mock.patch("tools.bench_models.subprocess.run")
    def test_vram_mb_no_smi(self, mock_run):
        mock_proc = mock.Mock()
        mock_proc.returncode = 1
        mock_run.return_value = mock_proc

        bm._baseline_mib = 0
        bm._current_sampler = None
        with mock.patch("torch.cuda.max_memory_allocated", side_effect=Exception, create=True):
            val = bm._vram_mb()
            self.assertEqual(val, 0)

if __name__ == "__main__":
    unittest.main()
