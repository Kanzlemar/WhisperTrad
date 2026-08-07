# WisprTrad converter - persistent process holding OpenCC in memory.
# Protocol: reads 4-byte LE length + UTF-8 bytes from stdin, writes the same back.
import sys
import struct
from opencc import OpenCC

cc = OpenCC("s2hk")

POST_FIX = [
    ("唔系", "唔係"),
    ("应该系", "應該係"),
    ("话系", "話係"),
    ("讲系", "講係"),
    ("都系", "都係"),
    ("先系", "先係"),
    ("仲系", "仲係"),
    ("真系", "真係"),
    ("就系", "就係"),
    ("先系", "先係"),
    ("系唔系", "係唔係"),
    ("唔确定", "唔確定"),
]

def convert(text):
    out = cc.convert(text)
    for src, dst in POST_FIX:
        out = out.replace(src, dst)
    return out


def main():
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        head = stdin.read(4)
        if not head or len(head) < 4:
            break
        (n,) = struct.unpack("<I", head)
        data = stdin.read(n)
        if len(data) < n:
            break
        text = data.decode("utf-8", errors="replace")
        result = convert(text)
        enc = result.encode("utf-8")
        stdout.write(struct.pack("<I", len(enc)))
        stdout.write(enc)
        stdout.flush()


if __name__ == "__main__":
    main()