# Tests for the in-process converter / TextShaper.
# OpenCC s2hk must run first, then the POST_FIX colloquial-phrase table lands
# on top — no subprocess, no framing. Language gating and configuration policy
# are encapsulated behind shape().
import copy
import unittest

import converter
from converter import POST_FIX, TextShaper, convert, shape, should_convert


class ConvertTest(unittest.TestCase):
    def test_plain_simplified_becomes_hk_traditional(self):
        """Core s2hk conversion turns simplified into Hong Kong traditional."""
        self.assertEqual(convert("你好世界"), "你好世界")
        self.assertEqual(convert("这个是什么"), "這個是什麼")

    def test_post_fix_applies_after_opencc(self):
        """Each POST_FIX phrase must be replaced with the HK colloquial form."""
        for src, dst in POST_FIX:
            with self.subTest(src=src):
                self.assertEqual(convert(src), dst)

    def test_post_fix_phrases_embedded_in_sentences(self):
        """POST_FIX replacements work mid-sentence, not just as whole strings."""
        self.assertEqual(convert("呢个应该系咩"), "呢個應該係咩")

    def test_non_chinese_text_passes_through(self):
        self.assertEqual(convert("Hello world 123"), "Hello world 123")


class TextShaperTest(unittest.TestCase):
    def test_custom_opencc_injection(self):
        class StubOpenCC:
            def convert(self, text):
                return text.upper()

        shaper = TextShaper(opencc_instance=StubOpenCC())
        self.assertEqual(shaper.convert("hello"), "HELLO")

    def test_shape_chinese_with_conversion_enabled(self):
        cfg = {"convert_to_traditional": True}
        result = shape("简体中文这个", language="zh", cfg=cfg)
        self.assertEqual(result, "簡體中文這個")

    def test_shape_cantonese_with_conversion_enabled(self):
        cfg = {"convert_to_traditional": True}
        result = shape("呢个应该系", language="yue", cfg=cfg)
        self.assertEqual(result, "呢個應該係")

    def test_shape_bypassed_when_language_is_english(self):
        cfg = {"convert_to_traditional": True}
        result = shape("Hello world", language="en", cfg=cfg)
        self.assertEqual(result, "Hello world")

    def test_shape_bypassed_when_conversion_disabled(self):
        cfg = {"convert_to_traditional": False}
        result = shape("简体中文", language="zh", cfg=cfg)
        self.assertEqual(result, "简体中文")

    def test_shape_empty_or_none_text(self):
        cfg = {"convert_to_traditional": True}
        self.assertEqual(shape("", language="zh", cfg=cfg), "")
        self.assertIsNone(shape(None, language="zh", cfg=cfg))

    def test_should_convert_policy(self):
        self.assertTrue(should_convert({"convert_to_traditional": True}, "zh"))
        self.assertTrue(should_convert({"convert_to_traditional": True}, "yue"))
        self.assertFalse(should_convert({"convert_to_traditional": False}, "zh"))
        self.assertFalse(should_convert({"convert_to_traditional": True}, "en"))
        self.assertFalse(should_convert({"convert_to_traditional": True}, ""))
        self.assertFalse(should_convert(None, "zh"))


if __name__ == "__main__":
    unittest.main()
