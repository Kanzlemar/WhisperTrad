# Tests for the delivery module. The paste-vs-typing choice and the type-mode
# newline rule are exercised with injected fakes for the low-level emitters —
# no win32, no real keystrokes.
import unittest

from delivery import Delivery


class FakeEmitters:
    def __init__(self):
        self.clipboard = []
        self.clipboard_result = True
        self.ctrl_v = 0
        self.unicode = []
        self.logs = []

    def set_clipboard(self, text):
        self.clipboard.append(text)
        return self.clipboard_result

    def send_ctrl_v(self):
        self.ctrl_v += 1

    def send_unicode(self, chars):
        self.unicode.append(chars)

    def log(self, msg):
        self.logs.append(msg)


class PasteModeTest(unittest.TestCase):
    def test_paste_mode_writes_clipboard_then_sends_ctrl_v(self):
        em = FakeEmitters()
        d = Delivery(set_clipboard=em.set_clipboard,
                     send_ctrl_v=em.send_ctrl_v,
                     send_unicode=em.send_unicode,
                     log=em.log)
        used = d.deliver("hello\nworld", "paste")
        self.assertEqual(used, "paste")
        self.assertEqual(em.clipboard, ["hello\nworld"])
        self.assertEqual(em.ctrl_v, 1)
        self.assertEqual(em.unicode, [])
        self.assertEqual(em.logs, [])

    def test_paste_mode_keeps_newlines_untouched(self):
        em = FakeEmitters()
        d = Delivery(set_clipboard=em.set_clipboard,
                     send_ctrl_v=em.send_ctrl_v)
        d.deliver("你好\n世界", "paste")
        self.assertEqual(em.clipboard, ["你好\n世界"])

    def test_clipboard_failure_logs_but_still_pastes(self):
        em = FakeEmitters()
        em.clipboard_result = False
        d = Delivery(set_clipboard=em.set_clipboard,
                     send_ctrl_v=em.send_ctrl_v,
                     send_unicode=em.send_unicode,
                     log=em.log)
        used = d.deliver("hi", "paste")
        self.assertEqual(used, "paste")
        self.assertEqual(em.ctrl_v, 1)
        self.assertEqual(em.logs, ["clipboard set failed"])


class TypeModeTest(unittest.TestCase):
    def test_type_mode_types_text_and_returns_type(self):
        em = FakeEmitters()
        d = Delivery(set_clipboard=em.set_clipboard,
                     send_ctrl_v=em.send_ctrl_v,
                     send_unicode=em.send_unicode)
        used = d.deliver("hello", "type")
        self.assertEqual(used, "type")
        self.assertEqual(em.unicode, ["hello"])
        self.assertEqual(em.clipboard, [])
        self.assertEqual(em.ctrl_v, 0)

    def test_type_mode_strips_newlines(self):
        em = FakeEmitters()
        d = Delivery(set_clipboard=em.set_clipboard,
                     send_ctrl_v=em.send_ctrl_v,
                     send_unicode=em.send_unicode)
        d.deliver("你好\n世界\r", "type")
        self.assertEqual(em.unicode, ["你好世界"])

    def test_unknown_mode_is_treated_as_paste(self):
        em = FakeEmitters()
        d = Delivery(set_clipboard=em.set_clipboard,
                     send_ctrl_v=em.send_ctrl_v)
        used = d.deliver("hi", "whatever")
        self.assertEqual(used, "paste")
        self.assertEqual(em.clipboard, ["hi"])
        self.assertEqual(em.ctrl_v, 1)


if __name__ == "__main__":
    unittest.main()