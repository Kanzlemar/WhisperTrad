# Tests for the in-process converter. OpenCC s2hk must run first, then the
# POST_FIX colloquial-phrase table lands on top — no subprocess, no framing.
import unittest

from converter import POST_FIX, convert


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


if __name__ == "__main__":
    unittest.main()
