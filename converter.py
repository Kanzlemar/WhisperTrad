# WhisperTrad converter - Simplified -> Hong Kong Traditional, in-process.
#
# OpenCC `s2hk` plus the POST_FIX colloquial-phrase corrections. Loaded
# directly by the main app (no subprocess, no 4-byte framing protocol).
from opencc import OpenCC

cc = OpenCC("s2hk")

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

def convert(text):
    out = cc.convert(text)
    for src, dst in POST_FIX:
        out = out.replace(src, dst)
    return out