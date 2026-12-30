import unittest
from unittest import mock
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tools import bench_models


class BenchVRAMTest(unittest.TestCase):
    @mock.patch("tools.bench_models._nvidia_smi_memory_used")
    def test_sampler_and_vram_calculation(self, mock_smi):
        mock_smi.side_effect = [100, 100, 500, 500, 200]
        sampler = bench_models._BenchVRAMSampler(interval=0.01)
        sampler.start()
        import time
        time.sleep(0.05)
        sampler.stop()
        self.assertTrue(len(sampler.samples) > 0)
        peak = max(sampler.samples)
        baseline = min(sampler.samples)
        self.assertEqual(peak, 500)
        self.assertEqual(baseline, 100)

    @mock.patch("tools.bench_models._nvidia_smi_memory_used", return_value=None)
    def test_nvidia_smi_missing(self, mock_smi):
        self.assertIsNone(bench_models._nvidia_smi_memory_used())


if __name__ == "__main__":
    unittest.main()
