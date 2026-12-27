# delivery.py - the seam between a dictation session and the focused window.
#
# One operation: ``deliver(text, mode)``. The paste-vs-typing choice is just a
# mode string the session reads from settings; this module owns the type-mode
# newline rule and the win32 machinery behind both mechanisms. The low-level
# emitters (clipboard write, Ctrl+V, per-char UNICODE typing) are injectable so
# the choice/ordering logic is unit-testable without a real desktop.
import ctypes
import ctypes.wintypes as wt
import struct
import threading
import time

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK_CONTROL = 0x11
VK_V = 0x56

USER32 = ctypes.WinDLL("user32", use_last_error=True)
KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class INPUTU(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", INPUTU)]


def text_to_utf16_units(text):
    """Convert a Unicode string into a list of 16-bit UTF-16 code units.

    BMP characters produce one 16-bit unit. Non-BMP characters (such as emojis
    or supplementary CJK ideographs) produce two surrogate code units
    (high surrogate + low surrogate).
    """
    if not text:
        return []
    raw = text.encode("utf-16-le")
    return list(struct.unpack("<%dH" % (len(raw) // 2), raw))


USER32.SendInput.restype = wt.DWORD
USER32.SendInput.argtypes = [wt.DWORD, ctypes.POINTER(INPUT), ctypes.c_int]
USER32.OpenClipboard.restype = wt.BOOL
USER32.OpenClipboard.argtypes = [wt.HWND]
USER32.EmptyClipboard.restype = wt.BOOL
USER32.CloseClipboard.restype = wt.BOOL
USER32.GetClipboardData.restype = wt.HANDLE
USER32.GetClipboardData.argtypes = [wt.UINT]
USER32.SetClipboardData.restype = wt.HANDLE
USER32.SetClipboardData.argtypes = [wt.UINT, wt.HGLOBAL]
KERNEL32.GlobalAlloc.restype = wt.HGLOBAL
KERNEL32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
KERNEL32.GlobalLock.restype = ctypes.c_void_p
KERNEL32.GlobalLock.argtypes = [wt.HGLOBAL]
KERNEL32.GlobalUnlock.restype = wt.BOOL
KERNEL32.GlobalUnlock.argtypes = [wt.HGLOBAL]


class Delivery:
    """Deliver a transcript into the focused window, paste or per-char typing.

    The default emitters drive the real clipboard / SendInput; tests inject
    fakes so the ``deliver`` ordering and the type-mode newline rule are the
    test surface.
    """

    def __init__(self, set_clipboard=None, send_ctrl_v=None, send_unicode=None,
                 get_clipboard=None, schedule_restore=None,
                 send_input=None, sleep_fn=None,
                 restore_clipboard=True, restore_delay_s=0.15,
                 log=None):
        self._set_clipboard = set_clipboard or self._default_clipboard
        self._send_ctrl_v = send_ctrl_v or self._default_send_ctrl_v
        self._send_unicode = send_unicode or self._default_send_unicode
        self._get_clipboard = get_clipboard or self._default_get_clipboard
        self._schedule_restore = schedule_restore or self._default_schedule_restore
        self._send_input = send_input or USER32.SendInput
        self._sleep = sleep_fn or time.sleep
        self._restore_clipboard = restore_clipboard
        self._restore_delay_s = restore_delay_s
        self._log = log or (lambda msg: None)

    # ---- public interface ----
    def deliver(self, text, mode):
        """Deliver ``text`` under ``mode`` (``"paste"`` or ``"type"``).

        Returns the mode actually used. In type mode newlines are stripped so
        typing can never trigger Enter; paste mode leaves the text untouched.
        """
        if mode == "type":
            text = text.replace("\r", "").replace("\n", "")
            self._send_unicode(text)
            return "type"
        prior_text = None
        if self._restore_clipboard:
            try:
                prior_text = self._get_clipboard()
            except Exception as e:
                self._log("clipboard get failed: " + repr(e))
        if not self._set_clipboard(text):
            self._log("clipboard set failed")
        self._send_ctrl_v()
        if prior_text:
            self._schedule_restore(prior_text)
        return "paste"

    # ---- default adapters (real win32) ----
    def _open_clipboard(self, retries=10, delay_s=0.01):
        """Open the clipboard with brief retries for transient lock contention."""
        for attempt in range(retries):
            if USER32.OpenClipboard(None):
                return True
            if attempt + 1 < retries:
                self._sleep(delay_s)
        return False

    def _default_get_clipboard(self):
        if not self._open_clipboard():
            self._log("clipboard get failed: OpenClipboard busy")
            return None
        try:
            hmem = USER32.GetClipboardData(CF_UNICODETEXT)
            if not hmem:
                return None
            mem = KERNEL32.GlobalLock(hmem)
            if not mem:
                return None
            try:
                return ctypes.wstring_at(mem)
            finally:
                KERNEL32.GlobalUnlock(hmem)
        except Exception:
            return None
        finally:
            USER32.CloseClipboard()

    def _default_schedule_restore(self, text):
        def worker():
            try:
                self._sleep(self._restore_delay_s)
                if self._set_clipboard(text):
                    self._log("clipboard restored")
                else:
                    self._log("clipboard restore failed: clipboard busy")
            except Exception as e:
                self._log("clipboard restore failed: " + repr(e))

        t = threading.Thread(target=worker, daemon=True)
        t.start()

    def _default_clipboard(self, text):
        if not self._open_clipboard():
            return False
        try:
            USER32.EmptyClipboard()
            data = text.encode("utf-16-le") + b"\x00\x00"
            hmem = KERNEL32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            if not hmem:
                return False
            mem = KERNEL32.GlobalLock(hmem)
            if not mem:
                return False
            try:
                ctypes.memmove(mem, data, len(data))
            finally:
                KERNEL32.GlobalUnlock(hmem)
            USER32.SetClipboardData(CF_UNICODETEXT, hmem)
            return True
        finally:
            USER32.CloseClipboard()

    def _default_send_ctrl_v(self):
        def mk(vk, up=False):
            i = INPUT()
            i.type = INPUT_KEYBOARD
            i.u.ki.wVk = vk
            i.u.ki.wScan = 0
            i.u.ki.dwFlags = KEYEVENTF_KEYUP if up else 0
            i.u.ki.dwExtraInfo = 0x57544144  # 'WTAD'
            return i

        arr = (INPUT * 4)(mk(VK_CONTROL), mk(VK_V),
                          mk(VK_V, True), mk(VK_CONTROL, True))
        r = USER32.SendInput(4, arr, ctypes.sizeof(INPUT))
        self._log("paste SendInput -> " + str(r) + "/4")

    def _default_send_unicode(self, chars):
        def mk(code_unit, up=False):
            i = INPUT()
            i.type = INPUT_KEYBOARD
            i.u.ki.wVk = 0
            i.u.ki.wScan = code_unit
            i.u.ki.dwFlags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)
            i.u.ki.dwExtraInfo = 0x58544144  # 'XTAD'
            return i

        code_units = text_to_utf16_units(chars)
        cb = ctypes.sizeof(INPUT)
        for unit in code_units:
            arr = (INPUT * 2)(mk(unit), mk(unit, True))
            r = self._send_input(2, arr, cb)
            if r != 2:
                self._log("type SendInput -> %d/%d unit=0x%04X" % (r, 2, unit))
            self._sleep(0.005)

