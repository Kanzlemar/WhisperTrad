# test_model_fit.py - pure VRAM 適合度 + 模型建議 logic. No GPU, no Qt.
import unittest
from unittest import mock

import model_fit as mf
import model_manager as mm

_SUPPORTED = {"int8_float16", "float16"}
_PEAKS = {
    ("whisper-large-v2-cantonese", "float16"): 4000,
    ("whisper-large-v2-cantonese", "int8_float16"): 2000,
    ("sensevoice", "float16"): 1000,
    ("whisper-large-v3", "float16"): 5000,
}


class _TablePatched(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(mm.VRAM_PEAKS_MIB, _PEAKS, clear=True)
        p.start()
        self.addCleanup(p.stop)


class FitLevelTest(unittest.TestCase):
    def test_boundaries(self):
        self.assertEqual(mf.fit_level(5024, 4000, 5024), mf.GOOD)
        self.assertEqual(mf.fit_level(5023, 4000, 5024), mf.TIGHT)
        self.assertEqual(mf.fit_level(4000, 4000, 5024), mf.TIGHT)
        self.assertEqual(mf.fit_level(3999, 4000, 5024), mf.LOW)

    def test_unknown_numbers_are_unassessed(self):
        self.assertEqual(mf.fit_level(None, 4000, 5024), mf.UNASSESSED)
        self.assertEqual(mf.fit_level(9000, None, None), mf.UNASSESSED)


class LanguageMappingTest(unittest.TestCase):
    def test_auto_is_cantonese_and_zh_variants_share_the_zh_table(self):
        self.assertEqual(mf.shortlist_language("auto"), "yue")
        self.assertEqual(mf.shortlist_language("yue"), "yue")
        self.assertEqual(mf.shortlist_language("zh-CN"), "zh")
        self.assertEqual(mf.shortlist_language("zh-TW"), "zh")
        self.assertEqual(mf.shortlist_language("en"), "en")
        self.assertEqual(mf.shortlist_language(None), "yue")


class RequirementTest(_TablePatched):
    def test_requirement_is_peak_and_peak_plus_one_gb(self):
        req = mf.requirement("whisper-large-v2-cantonese", "float16",
                             _SUPPORTED)
        self.assertEqual(req["min_mib"], 4000)
        self.assertEqual(req["rec_mib"], 5024)
        self.assertEqual(req["compute_type"], "float16")

    def test_auto_resolves_like_the_transcriber(self):
        req = mf.requirement("whisper-large-v2-cantonese", "auto",
                             _SUPPORTED)
        self.assertEqual(req["compute_type"], "int8_float16")
        self.assertEqual(req["min_mib"], 2000)
        self.assertEqual(req["rec_mib"], 3024)

    def test_sensevoice_is_always_float16(self):
        req = mf.requirement("sensevoice", "auto", _SUPPORTED)
        self.assertEqual(req["compute_type"], "float16")
        self.assertEqual(req["min_mib"], 1000)

    def test_unsupported_request_falls_back_like_the_transcriber(self):
        req = mf.requirement("whisper-large-v2-cantonese", "bfloat16",
                             _SUPPORTED)
        self.assertEqual(req["compute_type"], "int8_float16")

    def test_unmeasured_compute_type_is_unassessed_not_guessed(self):
        self.assertIsNone(mf.requirement("whisper-large-v2-cantonese",
                                         "float32", {"float16", "float32"}))
        self.assertEqual(
            mf.model_fit("whisper-large-v2-cantonese", 9000, "float32",
                         {"float16", "float32"}),
            mf.UNASSESSED)

    def test_unknown_model_is_unassessed(self):
        self.assertIsNone(mf.requirement("custom-repo-model", "float16",
                                         _SUPPORTED))

    def test_empty_supported_does_not_guess_float16_for_auto(self):
        self.assertIsNone(
            mf.effective_compute_type("whisper-large-v2-cantonese", "auto",
                                      set()))
        self.assertIsNone(
            mf.requirement("whisper-large-v2-cantonese", "auto", set()))
        self.assertEqual(
            mf.effective_compute_type("whisper-large-v2-cantonese", "float16",
                                      set()),
            "float16")
        self.assertEqual(
            mf.effective_compute_type("sensevoice", "auto", set()), "float16")


class RecommendTest(_TablePatched):
    def test_first_shortlist_model_that_meets_minimum(self):
        rec = mf.recommend("yue", 9000, "float16", _SUPPORTED)
        self.assertEqual(rec["model_id"], "whisper-large-v2-cantonese")
        self.assertEqual(rec["level"], mf.GOOD)
        self.assertEqual(rec["language"], "yue")

    def test_tight_is_still_recommended_and_labelled(self):
        rec = mf.recommend("yue", 4500, "float16", _SUPPORTED)
        self.assertEqual(rec["model_id"], "whisper-large-v2-cantonese")
        self.assertEqual(rec["level"], mf.TIGHT)

    def test_skips_a_model_below_its_minimum(self):
        rec = mf.recommend("yue", 3900, "float16", _SUPPORTED)
        self.assertEqual(rec["model_id"], "sensevoice")
        self.assertEqual(rec["level"], mf.GOOD)

    def test_none_when_nothing_meets_minimum(self):
        self.assertIsNone(mf.recommend("yue", 500, "float16", _SUPPORTED))

    def test_none_when_total_vram_is_unknown(self):
        self.assertIsNone(mf.recommend("yue", None, "float16", _SUPPORTED))

    def test_auto_uses_the_cantonese_shortlist(self):
        rec = mf.recommend("auto", 9000, "float16", _SUPPORTED)
        self.assertEqual(rec["language"], "yue")
        self.assertEqual(rec["model_id"], "whisper-large-v2-cantonese")

    def test_zh_variants_use_the_zh_shortlist(self):
        rec = mf.recommend("zh-TW", 9000, "float16", _SUPPORTED)
        self.assertEqual(rec["language"], "zh")
        self.assertEqual(rec["model_id"], "sensevoice")

    def test_unassessed_models_are_skipped(self):
        mm.VRAM_PEAKS_MIB.clear()
        mm.VRAM_PEAKS_MIB[("whisper-large-v3", "float16")] = 5000
        rec = mf.recommend("yue", 6000, "float16", _SUPPORTED)
        self.assertEqual(rec["model_id"], "whisper-large-v3")

    def test_compute_type_follows_the_requested_setting(self):
        rec = mf.recommend("yue", 2500, "auto", _SUPPORTED)
        self.assertEqual(rec["compute_type"], "int8_float16")
        self.assertEqual(rec["model_id"], "whisper-large-v2-cantonese")
        self.assertEqual(rec["level"], mf.TIGHT)


if __name__ == "__main__":
    unittest.main()
