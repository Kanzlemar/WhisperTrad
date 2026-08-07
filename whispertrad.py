# WhisperTrad - offline voice dictation app
# Hotkey: Ctrl + Windows -> press once to START recording, press again to STOP,
# transcribe (English + Cantonese), convert to HK Traditional, paste into the
# focused window.
#
# Requires Python 3.10 with: faster-whisper, ctranslate2 (cuda), sounddevice, numpy
import os
import sys
import time
import struct
import threading
import ctypes
import ctypes.wintypes as wt
import wave
import numpy as np

APP_TITLE = "WhisperTrad"

# ---------------- Win32 constants ----------------
WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012

VK_V = 0x56
VK_CONTROL = 0x11
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LWIN = 0x5B
VK_RWIN = 0x5C

USER32 = ctypes.WinDLL("user32", use_last_error=True)
KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
GDI32 = ctypes.WinDLL("gdi32", use_last_error=True)

LowLevelKeyboardProc = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("flags", wt.DWORD),
        ("hwndActive", wt.HWND),
        ("hwndFocus", wt.HWND),
        ("hwndCapture", wt.HWND),
        ("hwndMenuOwner", wt.HWND),
        ("hwndMoveSize", wt.HWND),
        ("hwndCaret", wt.HWND),
        ("rcCaret", wt.RECT),
    ]


HWND_TOPMOST = ctypes.c_void_p(-1).value


USER32.SetWindowsHookExW.restype = ctypes.c_void_p
USER32.SetWindowsHookExW.argtypes = [ctypes.c_int, LowLevelKeyboardProc,
                                     ctypes.c_void_p, wt.DWORD]
USER32.CallNextHookEx.restype = ctypes.c_ssize_t
USER32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                  ctypes.c_size_t, ctypes.c_size_t]

KERNEL32.GetModuleHandleW.restype = wt.HMODULE
KERNEL32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
KERNEL32.RtlZeroMemory.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
KERNEL32.RtlZeroMemory.restype = None
GDI32.CreateDIBSection.restype = wt.HBITMAP
GDI32.CreateDIBSection.argtypes = [wt.HDC, wt.LPVOID, wt.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
GDI32.DeleteObject.argtypes = [wt.HGDIOBJ]
GDI32.DeleteObject.restype = wt.BOOL
USER32.RegisterClassExW.restype = wt.ATOM
USER32.CreateWindowExW.restype = wt.HWND
USER32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
USER32.GetDC.restype = wt.HDC
USER32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
USER32.ReleaseDC.restype = ctypes.c_int
GDI32.CreateCompatibleDC.argtypes = [wt.HDC]
GDI32.CreateCompatibleDC.restype = wt.HDC
GDI32.DeleteDC.argtypes = [wt.HDC]
GDI32.DeleteDC.restype = wt.BOOL
GDI32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
GDI32.SelectObject.restype = wt.HGDIOBJ
GDI32.CreateFontW.restype = wt.HFONT
USER32.DrawTextW.argtypes = [wt.HDC, wt.LPCWSTR, ctypes.c_int,
                             ctypes.POINTER(wt.RECT), wt.UINT]
USER32.DrawTextW.restype = ctypes.c_int
GDI32.SetBkMode.argtypes = [wt.HDC, ctypes.c_int]
GDI32.SetBkMode.restype = ctypes.c_int
GDI32.SetTextColor.argtypes = [wt.HDC, wt.COLORREF]
GDI32.SetTextColor.restype = wt.COLORREF
USER32.UpdateLayeredWindow.argtypes = [
    wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT), ctypes.POINTER(wt.SIZE),
    wt.HDC, ctypes.POINTER(wt.POINT), wt.COLORREF, wt.LPVOID, wt.DWORD]
USER32.UpdateLayeredWindow.restype = wt.BOOL
USER32.SetWindowPos.argtypes = [
    wt.HWND, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wt.UINT]
USER32.SetWindowPos.restype = wt.BOOL
USER32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
USER32.ShowWindow.restype = wt.BOOL
USER32.DestroyWindow.argtypes = [wt.HWND]
USER32.DestroyWindow.restype = wt.BOOL
USER32.GetForegroundWindow.restype = wt.HWND
USER32.GetWindowThreadProcessId.restype = wt.DWORD
USER32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
USER32.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.POINTER(GUITHREADINFO)]
USER32.GetGUIThreadInfo.restype = wt.BOOL
USER32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
USER32.GetClientRect.restype = wt.BOOL
USER32.ClientToScreen.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
USER32.ClientToScreen.restype = wt.BOOL
USER32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
USER32.GetWindowRect.restype = wt.BOOL
USER32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
USER32.GetCursorPos.restype = wt.BOOL
USER32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
USER32.DefWindowProcW.restype = ctypes.c_ssize_t

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
WAV_SCRATCH = os.path.join(MODULE_DIR, "_tmp.wav")
LOG_PATH = os.path.join(MODULE_DIR, "app.log")
PY310 = r"C:\Users\kevin\AppData\Local\Programs\Python\Python310\python.exe"
CONVERTER_SCRIPT = os.path.join(MODULE_DIR, "converter.py")


def log(msg):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S") + " " + msg + "\n")
    except Exception:
        pass


# ---------------- Recorder ----------------
class Recorder:
    def __init__(self, sample_rate=16000):
        self.sample_rate = sample_rate
        self._chunks = []
        self._stream = None
        self._lock = threading.Lock()

    def start(self):
        import sounddevice as sd
        self._chunks = []

        def cb(indata, frames, t, status):
            with self._lock:
                self._chunks.append(indata.copy())

        self._stream = sd.InputStream(
            samplerate=self.sample_rate, channels=1, dtype="float32", callback=cb)
        self._stream.start()

    def stop(self):
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    def save_wav(self, path):
        with self._lock:
            if not self._chunks:
                return False
            data = np.concatenate(self._chunks, axis=0).flatten()
        data16 = (np.clip(data, -1, 1) * 32767).astype(np.int16)
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.sample_rate)
            w.writeframes(data16.tobytes())
        return True


# ---------------- Transcriber ----------------
_model = None
_NVIDIA_BINS = [
    os.path.join(sys.base_prefix, "Lib", "site-packages", "nvidia", "cublas", "bin"),
    os.path.join(sys.base_prefix, "Lib", "site-packages", "nvidia", "cudnn", "bin"),
    os.path.join(sys.base_prefix, "Lib", "site-packages", "nvidia", "cuda_nvrtc", "bin"),
]


def get_model():
    global _model
    if _model is None:
        import faster_whisper
        for _d in _NVIDIA_BINS:
            if os.path.isdir(_d):
                os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")
        from faster_whisper import WhisperModel
        _model = WhisperModel("small", device="cuda", compute_type="float16")
    return _model


def transcribe_wav(path):
    model = get_model()
    segments, info = model.transcribe(path, vad_filter=True)
    text = "".join(seg.text for seg in segments).strip()
    return text, info.language


# ---------------- Simplified -> Traditional ----------------
class TradConverter:
    def __init__(self, python_exe, script):
        self._proc = None
        self._lock = threading.Lock()
        self._python_exe = python_exe
        self._script = script

    def start(self):
        import subprocess
        self._proc = subprocess.Popen(
            [self._python_exe, self._script],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            creationflags=0x08000000)  # CREATE_NO_WINDOW

    def convert(self, text):
        with self._lock:
            data = text.encode("utf-8")
            self._proc.stdin.write(struct.pack("<I", len(data)) + data)
            self._proc.stdin.flush()
            head = self._proc.stdout.read(4)
            if len(head) < 4:
                return text
            (n,) = struct.unpack("<I", head)
            return self._proc.stdout.read(n).decode("utf-8", "replace")

    def stop(self):
        try:
            if self._proc:
                self._proc.kill()
        except Exception:
            pass


# ---------------- Clipboard + paste ----------------
def clipboard_set_text(text):
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    OpenClipboard = USER32.OpenClipboard
    OpenClipboard.restype = wt.BOOL
    EmptyClipboard = USER32.EmptyClipboard
    EmptyClipboard.restype = wt.BOOL
    SetClipboardData = USER32.SetClipboardData
    SetClipboardData.restype = wt.HANDLE
    CloseClipboard = USER32.CloseClipboard
    CloseClipboard.restype = wt.BOOL

    GlobalAlloc = KERNEL32.GlobalAlloc
    GlobalAlloc.restype = wt.HGLOBAL
    GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
    GlobalLock = KERNEL32.GlobalLock
    GlobalLock.restype = ctypes.c_void_p
    GlobalLock.argtypes = [wt.HGLOBAL]
    GlobalUnlock = KERNEL32.GlobalUnlock
    GlobalUnlock.restype = wt.BOOL
    GlobalUnlock.argtypes = [wt.HGLOBAL]
    SetClipboardData.argtypes = [wt.UINT, wt.HGLOBAL]

    if not OpenClipboard(None):
        return False
    try:
        EmptyClipboard()
        data = text.encode("utf-16-le") + b"\x00\x00"
        hmem = GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not hmem:
            return False
        mem = GlobalLock(hmem)
        if not mem:
            return False
        try:
            ctypes.memmove(mem, data, len(data))
        finally:
            GlobalUnlock(hmem)
        SetClipboardData(CF_UNICODETEXT, hmem)
        return True
    finally:
        CloseClipboard()


def send_paste():
    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                    ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [("type", wt.DWORD), ("u", KEYBDINPUT)]

    def mk(vk, up=False):
        i = INPUT()
        i.type = INPUT_KEYBOARD
        i.wVk = vk
        i.wScan = 0
        i.dwFlags = KEYEVENTF_KEYUP if up else 0
        i.dwExtraInfo = 0x57544144  # 'WTAD'
        return i

    USER32.SendInput.restype = wt.DWORD
    USER32.SendInput.argtypes = [wt.DWORD, ctypes.POINTER(INPUT), ctypes.c_int]
    arr = (INPUT * 4)(mk(VK_CONTROL), mk(VK_V), mk(VK_V, True), mk(VK_CONTROL, True))
    USER32.SendInput(4, arr, ctypes.sizeof(INPUT))


# ---------------- State ----------------
class AppState:
    def __init__(self):
        self.recording = False
        self.recorder = None
        self.converter = None
        self.busy = False
        self.ctrl_down = False
        self.win_down = False


STATE = AppState()

_balloon_available = False
_tray_icon = None
_hook_cb_ref = None


# ---------------- Floating bubble UI ----------------
class Bubble:
    """Small always-on-top pill bubble like Wispr Flow's popover.

    Pure Win32 layered window with per-pixel alpha -> rounded corners, no
    titlebar, no taskbar entry, and it never steals keyboard focus.
    """

    WS_EX_TOPMOST = 0x00000008
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_LAYERED = 0x00080000
    WS_POPUP = 0x80000000
    ULW_ALPHA = 0x00000002
    AC_SRC_OVER = 0x00
    AC_SRC_ALPHA = 0x01

    BG = (30, 30, 35, 255)          # (B,G,R,A)
    FG = (250, 250, 250, 255)
    ACCENT = (110, 220, 255, 255)   # light cyan
    FONT_NAME = "Segoe UI Semibold"
    PAD_X = 16
    PAD_Y = 9
    R = 16                           # corner radius

    def __init__(self, font_size=12):
        self.font_size = font_size
        self._hwnd = None
        self._shown = False
        self._hide_timer = None
        self._make_window()

    # ---- window plumbing ----
    def _make_window(self):
        wc_name = "WhisperTradBubble"
        wndproc = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)(
            lambda h, m, w, l: USER32.DefWindowProcW(h, m, w, l))

        class WNDCLASSEX(ctypes.Structure):
            _fields_ = [
                ("cbSize", wt.UINT), ("style", wt.UINT),
                ("lpfnWndProc", ctypes.c_void_p), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE),
                ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
                ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON),
            ]

        wc = WNDCLASSEX()
        wc.cbSize = ctypes.sizeof(WNDCLASSEX)
        wc.lpfnWndProc = ctypes.cast(wndproc, ctypes.c_void_p)
        wc.lpszClassName = wc_name
        wc.hInstance = KERNEL32.GetModuleHandleW(None)
        self._wndproc_ref = wndproc
        cls_atom = USER32.RegisterClassExW(ctypes.byref(wc))
        if not cls_atom:
            raise ctypes.WinError(ctypes.get_last_error())

        style = self.WS_POPUP
        ex = self.WS_EX_TOPMOST | self.WS_EX_TOOLWINDOW | self.WS_EX_LAYERED
        hwnd = USER32.CreateWindowExW(
            ex, wc_name, "WhisperTrad", style,
            0, 0, 1, 1, None, None, wc.hInstance, None)
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self._hwnd = hwnd

    # ---- text metrics ----
    def _text_size(self, text):
        hdc = USER32.GetDC(self._hwnd)
        try:
            hfont = self._make_font(hdc)
            old = GDI32.SelectObject(hdc, hfont)
            rc = wt.RECT(0, 0, 0, 0)
            USER32.DrawTextW(hdc, text, -1, ctypes.byref(rc),
                             0x400 | 0x200 | 0x00000004)  # DT_CALCRECT|DT_NOPREFIX|DT_CENTER
            w = rc.right - rc.left
            h = rc.bottom - rc.top
            GDI32.SelectObject(hdc, old)
            GDI32.DeleteObject(hfont)
            return w, h
        finally:
            USER32.ReleaseDC(self._hwnd, hdc)

    def _make_font(self, hdc):
        hfont = GDI32.CreateFontW(
            -self.font_size, 0, 0, 0, 400, 0, 0, 0,
            1, 0, 0, 0, 0, self.FONT_NAME)
        return hfont

# ---- paint ----
    def _draw(self, text, w, h, accent=False):
        import struct
        import math
        try:
            # DIB section, 32bpp
            hdc = USER32.GetDC(self._hwnd)
            mem = GDI32.CreateCompatibleDC(hdc)
            bi = struct.pack(
                "<IiiHHIIiiII", 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            bits = ctypes.c_void_p()
            hbmp = GDI32.CreateDIBSection(
                hdc, bi, 0, ctypes.byref(bits), None, 0)
            old = GDI32.SelectObject(mem, hbmp)
            try:
                # clear to transparent
                n = w * h
                KERNEL32.RtlZeroMemory(bits, n * 4)
                px = ctypes.cast(
                    bits, ctypes.POINTER(ctypes.c_ubyte * (n * 4))).contents

                def inside(x, y):
                    # rounded-rect test (corner radius R)
                    x0, y0 = self.R, self.R
                    x1, y1 = w - 1 - self.R, h - 1 - self.R
                    if x < x0 or x > x1:
                        cx = x0 if x < x0 else x1
                        if y < y0 or y > y1:
                            cy = y0 if y < y0 else y1
                            if (x - cx) ** 2 + (y - cy) ** 2 > self.R ** 2:
                                return False
                    return True

                # 1) draw the pill body OPAQUE (alpha 255) so subsequent GDI
                #    text keeps full alpha and renders with correct colors.
                bg_r, bg_g, bg_b = self.BG[:3]
                for y in range(h):
                    for x in range(w):
                        if inside(x, y):
                            i = (y * w + x) * 4
                            px[i] = bg_b
                            px[i + 1] = bg_g
                            px[i + 2] = bg_r
                            px[i + 3] = 255

                # 2) text (drawn onto opaque body so glyphs are solid)
                hfont = self._make_font(mem)
                oldf = GDI32.SelectObject(mem, hfont)
                GDI32.SetBkMode(mem, 1)  # TRANSPARENT
                color = self.ACCENT if accent else self.FG
                GDI32.SetTextColor(mem, color[2] | (color[1] << 8) | (color[0] << 16))
                tr = wt.RECT(self.PAD_X, 7, w - self.PAD_X, h - 3)
                USER32.DrawTextW(mem, text, -1, ctypes.byref(tr),
                                 0x00000004 | 0x00000040 | 0x00000001)  # CENTER|VCENTER|SINGLELINE
                GDI32.SelectObject(mem, oldf)
                GDI32.DeleteObject(hfont)

                # 3) rounded corners: cut transparent hole w/ AA (premultiplied)
                for y in range(h):
                    for x in range(w):
                        i = (y * w + x) * 4
                        if px[i + 3] == 0:
                            continue
                        if inside(x, y):
                            continue
                        corners = []
                        if x < self.R and y < self.R:
                            corners.append((self.R, self.R))
                        if x >= w - self.R and y < self.R:
                            corners.append((w - 1 - self.R, self.R))
                        if x < self.R and y >= h - self.R:
                            corners.append((self.R, h - 1 - self.R))
                        if x >= w - self.R and y >= h - self.R:
                            corners.append((w - 1 - self.R, h - 1 - self.R))
                        if not corners:
                            continue
                        cx, cy = corners[0]
                        d = self.R - math.sqrt((x - cx) ** 2 + (y - cy) ** 2)
                        if d <= 0:
                            px[i + 3] = 0
                            px[i] = px[i + 1] = px[i + 2] = 0
                            continue
                        a = int(max(0, min(1, d)) * 255)
                        px[i] = (bg_b * a) // 255
                        px[i + 1] = (bg_g * a) // 255
                        px[i + 2] = (bg_r * a) // 255
                        px[i + 3] = a

                # per-pixel alpha blend onto window
                bf = struct.pack("<BBBB", self.AC_SRC_OVER, 0, 255, self.AC_SRC_ALPHA)
                pt_src = wt.POINT(0, 0)
                size = wt.SIZE(w, h)
                pt_dst = wt.POINT(self._x, self._y)
                ok = USER32.UpdateLayeredWindow(
                    self._hwnd, hdc, ctypes.byref(pt_dst), ctypes.byref(size),
                    mem, ctypes.byref(pt_src), 0, bf, self.ULW_ALPHA)
            finally:
                GDI32.SelectObject(mem, old)
                GDI32.DeleteObject(hbmp)
                GDI32.DeleteDC(mem)
                USER32.ReleaseDC(self._hwnd, hdc)
        except Exception as e:
            log("bubble draw error: " + repr(e))

    # ---- public ----
    def show(self, text, accent=False, hold_s=0):
        try:
            if self._hwnd:
                tw, th = self._text_size(text)
                w = tw + self.PAD_X * 2
                h = th + self.PAD_Y * 2
                x, y = _bubble_position(w, h)
                self._x, self._y = x, y
                self._draw(text, w, h, accent)
                USER32.SetWindowPos(self._hwnd, HWND_TOPMOST,
                                    x, y, w, h, 0x0002 | 0x0010)  # NOACTIVATE|SHOWWINDOW
                SW_SHOWNOACTIVATE = 4
                USER32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
                self._shown = True
                self._schedule_hide(hold_s)
        except Exception as e:
            log("bubble show error: " + repr(e))

    def hide(self):
        if self._hwnd and self._shown:
            USER32.ShowWindow(self._hwnd, 0)
            self._shown = False
        if self._hide_timer:
            self._hide_timer.cancel()
            self._hide_timer = None

    def _schedule_hide(self, hold_s):
        if self._hide_timer:
            self._hide_timer.cancel()
        if hold_s and hold_s > 0:
            self._hide_timer = threading.Timer(hold_s, self.hide)
            self._hide_timer.daemon = True
            self._hide_timer.start()
        else:
            self._hide_timer = None

    def destroy(self):
        if self._hide_timer:
            self._hide_timer.cancel()
        if self._hwnd:
            USER32.DestroyWindow(self._hwnd)
            self._hwnd = None


def _bubble_position(w, h):
    """Place the bubble just above the caret of the focused window, falling
    back to the top edge of the focused window, then the cursor."""
    fg = USER32.GetForegroundWindow()
    if fg:
        # try caret position first
        tid = USER32.GetWindowThreadProcessId(fg, None)
        gui = GUITHREADINFO()
        gui.cbSize = ctypes.sizeof(GUITHREADINFO)
        if tid and USER32.GetGUIThreadInfo(tid, ctypes.byref(gui)) and gui.hwndCaret:
            rc = wt.RECT()
            USER32.GetClientRect(gui.hwndCaret, ctypes.byref(rc))
            pt = wt.POINT(0, 0)
            USER32.ClientToScreen(gui.hwndCaret, ctypes.byref(pt))
            cx = pt.x
            cy = pt.y
            if 0 <= cx < 4000 and 0 <= cy < 4000:
                return max(0, min(cx - w // 2, 4000 - w)), max(0, cy - h - 8)
    if fg:
        rc = wt.RECT()
        USER32.GetWindowRect(fg, ctypes.byref(rc))
        cx = (rc.left + rc.right) // 2 - w // 2
        cy = rc.top + 10
        return max(0, cx), max(0, cy)
    pt = wt.POINT()
    USER32.GetCursorPos(ctypes.byref(pt))
    return max(0, pt.x - w // 2), max(0, pt.y - h - 10)


_bubble = None


def notify(msg, accent=False, hold_s=2.5):
    log(msg)
    if _bubble is not None:
        _bubble.show(msg, accent=accent, hold_s=hold_s)
    if _balloon_available and _tray_icon is not None:
        try:
            _tray_icon.BalloonTipText = msg
            _tray_icon.BalloonTipTitle = APP_TITLE
            _tray_icon.ShowBalloonTip(2000)
        except Exception:
            pass


def tray_status():
    global _balloon_available
    try:
        import threading as _t
        if _balloon_available and _tray_icon is not None:
            _tray_icon.BalloonTipText = "Recording" if STATE.recording else "Idle"
            _tray_icon.ShowBalloonTip(500)
    except Exception:
        pass


# ---------------- Hotkey handling ----------------
def on_hotkey():
    """Toggle recording, then stop -> transcribe -> convert -> paste."""
    if STATE.busy:
        notify("Still processing, please wait...")
        return
    if not STATE.recording:
        STATE.recording = True
        STATE.recorder = Recorder()
        STATE.recorder.start()
        log("REC_START")
        notify("● Recording... 再按 Ctrl+Win 停止", accent=True, hold_s=0)
    else:
        STATE.recording = False
        STATE.busy = True
        log("REC_STOP, transcribing")
        notify("Transcribing...")
        STATE.recorder.stop()

        def worker():
            try:
                if not STATE.recorder.save_wav(WAV_SCRATCH):
                    log("no audio captured")
                    notify("No audio captured")
                    return
                text, lang = transcribe_wav(WAV_SCRATCH)
                log("transcribed lang=" + str(lang) + " text=[" + text + "]")
                if not text:
                    notify("Nothing heard")
                    return
                if lang and lang.startswith("zh"):
                    text = STATE.converter.convert(text)
                    log("converted=[" + text + "]")
                text, lang = transcribe_wav(WAV_SCRATCH)
                log("transcribed lang=" + str(lang) + " text=[" + text + "]")
                if not text:
                    notify("Nothing heard")
                    return
                if lang and lang.startswith("zh"):
                    text = STATE.converter.convert(text)
                    log("converted=[" + text + "]")
                clipboard_set_text(text)
                send_paste()
                log("pasted")
                notify("Pasted", accent=True, hold_s=1.6)
            except Exception as e:
                log("ERROR: " + repr(e))
                notify("Error", accent=True, hold_s=3)
            finally:
                STATE.busy = False

        threading.Thread(target=worker, daemon=True).start()


def hook_proc(nCode, wParam, lParam):
    if nCode >= 0:
        kbd = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        vk = kbd.vkCode
        msg = wParam
        down = msg in (WM_KEYDOWN, WM_SYSKEYDOWN)
        up = msg in (WM_KEYUP, WM_SYSKEYUP)

        if vk in (VK_CONTROL, VK_LCONTROL, VK_RCONTROL):
            STATE.ctrl_down = bool(down)
        elif vk in (VK_LWIN, VK_RWIN):
            STATE.win_down = bool(down)

        # trigger on the moment BOTH are pressed (ctrl held, win just went down)
        if down and vk in (VK_LWIN, VK_RWIN) and STATE.ctrl_down:
            on_hotkey()
            return 1  # swallow so it doesn't open Start menu

    return USER32.CallNextHookEx(None, nCode, wParam, lParam)


# ---------------- Main ----------------
def main():
    global _balloon_available, _tray_icon

    STATE.converter = TradConverter(PY310, CONVERTER_SCRIPT)
    try:
        STATE.converter.start()
    except Exception as e:
        print("converter failed:", e)

    # floating status bubble (Wispr Flow style)
    try:
        global _bubble
        _bubble = Bubble(font_size=13)
        notify("WhisperTrad ready", accent=True, hold_s=3)
    except Exception as e:
        log("bubble init failed: " + repr(e))
        _bubble = None

    hook_proc_cb = LowLevelKeyboardProc(hook_proc)
    global _hook_cb_ref
    _hook_cb_ref = hook_proc_cb
    hook = USER32.SetWindowsHookExW(WH_KEYBOARD_LL, hook_proc_cb, None, 0)
    if not hook:
        print("SetWindowsHookEx failed:", ctypes.get_last_error())
        return
    print("WhisperTrad running. Press Ctrl+Win to talk.")
    print("Hook:", hex(hook))

    msg = wt.MSG()
    while USER32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        USER32.TranslateMessage(ctypes.byref(msg))
        USER32.DispatchMessageW(ctypes.byref(msg))

    USER32.UnhookWindowsHookEx(hook)


if __name__ == "__main__":
    main()


