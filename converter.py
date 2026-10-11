# WhisperTrad converter - Simplified -> Hong Kong Traditional, in-process.
#
# Deep module encapsulating language gating, OpenCC `s2hk` conversion,
# and colloquial Cantonese POST_FIX phrase corrections behind a unified
# text shaping interface.
from opencc import OpenCC

# POST_FIX sources are the post-OpenCC (traditional) forms — OpenCC already
# converts the surrounding chars (讲->講, 应该->應該), so matching the
# simplified spellings would never hit. Only the 系->係 colloquial shift is
# left over; 就系 and 唔确定 are already right after OpenCC.
POST_FIX = [
    ("唔系", "唔係"),
    ("應該系", "應該係"),
    ("話系", "話係"),
    ("講系", "講係"),
    ("都系", "都係"),
    ("先系", "先係"),
    ("仲系", "仲係"),
    ("真系", "真係"),
    ("系唔係", "係唔係"),
]


def should_convert(cfg, language):
    """Whether transcribed text for `language` should pass through the trad converter."""
    if not cfg or not cfg.get("convert_to_traditional", True):
        return False
    if not bool(language):
        return False
    return language.startswith("zh") or language.startswith("yue")


class TextShaper:
    """Unified text post-processing seam.

    Encapsulates language gating, OpenCC conversion, and phrase correction.
    Accepts an injectable OpenCC converter for isolated testing.
    """

    def __init__(self, opencc_instance=None):
        self._cc = opencc_instance if opencc_instance is not None else OpenCC("s2hk")

    def convert(self, text):
        """Unconditionally convert simplified Chinese text to Hong Kong Traditional."""
        out = self._cc.convert(text)
        for src, dst in POST_FIX:
            out = out.replace(src, dst)
        return out

    def shape(self, text, language="", cfg=None):
        """Shape transcribed text based on language and configuration policy.

        If the configuration enables conversion and the language is Chinese/Cantonese,
        returns traditional text with Cantonese colloquial corrections. Otherwise
        returns the text untouched.
        """
        if not text:
            return text
        if should_convert(cfg, language):
            return self.convert(text)
        return text


_default_shaper = TextShaper()
cc = _default_shaper._cc


def convert(text):
    return _default_shaper.convert(text)


def shape(text, language="", cfg=None):
    return _default_shaper.shape(text, language=language, cfg=cfg)
