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
        self.current_clipboard = None
        self.scheduled_restores = []

    def get_clipboard(self):
        return self.current_clipboard

    def set_clipboard(self, text):
        self.clipboard.append(text)
        self.current_clipboard = text
        return self.clipboard_result

    def schedule_restore(self, text):
        self.scheduled_restores.append(text)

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

    def test_paste_mode_snapshots_and_schedules_clipboard_restore(self):
        em = FakeEmitters()
        em.current_clipboard = "previously copied password"
        d = Delivery(set_clipboard=em.set_clipboard,
                     send_ctrl_v=em.send_ctrl_v,
                     get_clipboard=em.get_clipboard,
                     schedule_restore=em.schedule_restore,
                     restore_clipboard=True)
        used = d.deliver("new dictated text", "paste")
        self.assertEqual(used, "paste")
        self.assertEqual(em.clipboard, ["new dictated text"])
        self.assertEqual(em.ctrl_v, 1)
        self.assertEqual(em.scheduled_restores, ["previously copied password"])

    def test_paste_mode_does_not_restore_if_clipboard_was_empty(self):
        em = FakeEmitters()
        em.current_clipboard = None
        d = Delivery(set_clipboard=em.set_clipboard,
                     send_ctrl_v=em.send_ctrl_v,
                     get_clipboard=em.get_clipboard,
                     schedule_restore=em.schedule_restore,
                     restore_clipboard=True)
        d.deliver("text", "paste")
        self.assertEqual(em.scheduled_restores, [])

    def test_paste_mode_does_not_restore_when_restore_disabled(self):
        em = FakeEmitters()
        em.current_clipboard = "existing text"
        d = Delivery(set_clipboard=em.set_clipboard,
                     send_ctrl_v=em.send_ctrl_v,
                     get_clipboard=em.get_clipboard,
                     schedule_restore=em.schedule_restore,
                     restore_clipboard=False)
        d.deliver("text", "paste")
        self.assertEqual(em.scheduled_restores, [])

    def test_paste_mode_clipboard_get_exception_does_not_crash(self):
        em = FakeEmitters()
        def faulty_get():
            raise RuntimeError("Clipboard locked by another app")
        d = Delivery(set_clipboard=em.set_clipboard,
                     send_ctrl_v=em.send_ctrl_v,
                     get_clipboard=faulty_get,
                     schedule_restore=em.schedule_restore,
                     restore_clipboard=True,
                     log=em.log)
        used = d.deliver("text", "paste")
        self.assertEqual(used, "paste")
        self.assertEqual(em.ctrl_v, 1)
        self.assertTrue(any("clipboard get failed" in msg for msg in em.logs))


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