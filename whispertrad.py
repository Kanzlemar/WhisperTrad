#! python3.10
# WhisperTrad - offline voice dictation app
# Hotkey: Ctrl + Windows -> press once to START recording, press again to STOP,
# transcribe (English + Cantonese), convert to HK Traditional, deliver into the
# focused window (clipboard+Ctrl+V paste, or per-char typing).
#
# Requires Python 3.10 with: faster-whisper, ctranslate2 (cuda), sounddevice, numpy
import time
import struct
import sys
import os
import threading
import queue
import traceback
import ctypes
import ctypes.wintypes as wt
import collections

APP_TITLE = "WhisperTrad"

# ---------------- Win32 constants ----------------
WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012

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
USER32.SetProcessDpiAwarenessContext.restype = ctypes.c_long
USER32.SetProcessDpiAwarenessContext.argtypes = [wt.HANDLE]
USER32.GetDpiForSystem.restype = wt.UINT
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
USER32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
USER32.PostThreadMessageW.restype = wt.BOOL
USER32.GetSystemMetrics.argtypes = [ctypes.c_int]
USER32.GetSystemMetrics.restype = ctypes.c_int
USER32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
USER32.DefWindowProcW.restype = ctypes.c_ssize_t


def current_settings():
    """The validated settings snapshot (config store); cold-read until started.

    ``main()`` opens the store before the hook, warmup and tray run, so the
    per-keydown JSON parse is gone: readers share one validated snapshot that
    ``replace`` swaps on save. Before the store exists (import time, tests)
    the behaviour is the old cold read.
    """
    if _cfg_store is not None:
        return _cfg_store.get()
    return settings_mod.get_settings(paths.settings_file())


def log(msg):
    try:
        with open(paths.log_path(), "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S") + " " + msg + "\n")
    except Exception:
        pass


def redirect_stdio(log_path):
    """Return append-mode stdout/stderr handles on the given log file.

    Replaces the process's print/error streams (used by main() so that in a
    windowed build — no console — everything print()s into app.log instead of
    into the void, and third-party warnings are captured too). Returns
    (out_handle, err_handle).
    """
    out = open(log_path, "a", encoding="utf-8", buffering=1)
    err = open(log_path, "a", encoding="utf-8", buffering=1)
    return out, err


def _safe_format_exc(etype, value, tb):
    """Format an exception traceback to a single string, never raising."""
    try:
        return "".join(traceback.format_exception(etype, value, tb)).rstrip()
    except Exception:
        return ""


def install_excepthooks(log_fn):
    """Install excepthooks that route tracebacks to ``log_fn``.

    Covers both the main thread (sys.excepthook) and worker threads
    (threading.excepthook), so crashes in a windowed build are never silent.
    Returns the installed callables so tests can drive them directly.
    """
    def main_hook(etype, value, tb):
        try:
            log_fn(_safe_format_exc(etype, value, tb))
        except Exception:
            pass

    def thread_hook(args):
        try:
            log_fn(_safe_format_exc(
                args.exc_type, args.exc_value, args.exc_traceback))
        except Exception:
            pass

    sys.excepthook = main_hook
    threading.excepthook = thread_hook
    return main_hook, thread_hook


import audio_io
import build_stamp
import config_store
import controller as _controller_mod
import converter
import delivery
import instance
import paths
import settings as settings_mod
from gestures import GestureDetector
from session import Session
from transcriber import Transcriber

# ---------------- AppState -> session state ----------------
_controller = None  # the DictationController, wired once in main()
_cfg_store = None   # the ConfigStore (settings snapshot), wired once in main()

_balloon_available = False
_tray_icon = None
_main_thread_id = None
_hook_cb_ref = None
_gesture = None
_transcriber = None
_session = None
_bubble = None
_settings_win = None
_log_win = None
_settings_win_lock = threading.Lock()
_settings_gui_reqs = queue.Queue()
_settings_gui_ready = threading.Event()
_settings_gui_boot_error = None
_settings_gui_thread = None
_settings_gui_lock = threading.Lock()


def _timer_schedule(delay, fn):
    t = threading.Timer(delay, fn)
    t.daemon = True
    t.start()
    return t


def _timer_cancel(handle):
    if handle is not None:
        try:
            handle.cancel()
        except Exception:
            pass


# ---------------- Simplified -> Traditional ----------------
# In-process via the converter module (OpenCC s2hk + POST_FIX). No subprocess,
# no python.exe �X works identically under PyInstaller.



# ---------------- Floating bubble UI -----------------------------
# Wispr-Flow style status bubble: hotkey press reveals a rounded bar at the
# bottom-center of the primary screen showing a circular mic icon. State is
# conveyed purely by colour + animation (no persistent text except the
# "已貼入" confirmation). Pure Win32 layered window, per-pixel alpha, no GPU.


def _lerp(a, b, t):
    return a + (b - a) * t


def _segment_dist(px, py, ax, ay, bx, by):
    """Distance from point (px,py) to segment (a)-(b)."""
    vx, vy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    c1 = vx * wx + vy * wy
    if c1 <= 0:
        return ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
    c2 = vx * vx + vy * vy
    if c2 <= c1:
        return ((px - bx) ** 2 + (py - by) ** 2) ** 0.5
    t = c1 / c2
    return ((px - (ax + vx * t)) ** 2 + (py - (ay + vy * t)) ** 2) ** 0.5


# The painter's view of the bubble at one instant: every mutable field it
# reads, captured together under _anim_lock so a rendered frame can never mix
# state from two mode transitions.
_BubbleSnap = collections.namedtuple(
    "_BubbleSnap", "mode text phase shake cnv_w cnv_h x y")


class Bubble:
    """Always-on-top rounded mic bubble (Wispr Flow style).

    States: recording / processing (pulsing halo), done (green check + text),
    error (red), generic text pill. Pure Win32 layered window; the whole thing
    is rasterised into a 32bpp premultiplied DIB with a smooth shadow, then
    blended with UpdateLayeredWindow. Small canvas so re-rendering per frame
    for the pulse animation is cheap (target ~30fps during animation only).
    """

    WS_EX_TOPMOST = 0x00000008
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_LAYERED = 0x00080000
    WS_POPUP = 0x80000000
    ULW_ALPHA = 0x00000002

    FONT_NAME = "Segoe UI Semibold"
    FONT_WEIGHT = 700
    PAD_X = 12
    PAD_Y = 6
    R = 16                          # corner radius
    SHADOW = 6                      # px of soft drop shadow around the body
    BODY = 35                       # icon-box side length
    ICON = 19                       # icon draw size (px)
    ICON_GAP = 6                    # gap between icon and label text

    CYAN = (34, 210, 255)          # (R,G,B)
    AMBER = (255, 194, 77)
    GREEN = (52, 224, 138)
    RED = (255, 93, 93)
    GREY = (150, 156, 170)
    VIOLET = (170, 130, 255)
    FG = (235, 238, 245)

    IDLE_BODY = (34, 38, 46, 24, 27, 34)          # (topR,topG,topB,botR,botG,botB)
    REC_BODY = (20, 74, 96, 12, 48, 66)
    PROC_BODY = (96, 74, 24, 64, 44, 16)
    DONE_BODY = (28, 88, 56, 16, 54, 36)
    ERR_BODY = (110, 40, 40, 68, 24, 24)
    LOCKED_BODY = (62, 46, 100, 40, 28, 70)

    def __init__(self, font_size=11):
        # The process is per-monitor V2 aware, so GDI pixels are physical.
        # Scale every geometric constant + font size by the device factor so
        # the bubble keeps its intended size on hi-DPI displays.
        try:
            dpi = USER32.GetDpiForSystem()
        except Exception:
            dpi = 96
        self._scale = dpi / 96.0
        self.font_size = int(round(font_size * self._scale))
        self.PAD_X = int(round(12 * self._scale))
        self.PAD_Y = int(round(6 * self._scale))
        self.R = int(round(16 * self._scale))
        self.SHADOW = int(round(6 * self._scale))
        self.BODY = int(round(35 * self._scale))
        self.ICON = int(round(19 * self._scale))
        self.ICON_GAP = int(round(6 * self._scale))
        self._hwnd = None
        self._shown = False
        self._hide_timer = None
        self._anim_thread = None
        self._anim_token = 0
        self._anim_stop = threading.Event()
        self._anim_lock = threading.Lock()
        self._phase = 0.0
        self._shake = 0.0
        self._mode = "text"
        self._text = ""
        self._cnv_w = 0
        self._cnv_h = 0
        self._x = 0
        self._y = 0
        self._cache = {}
        self._make_window()

    # ---- window plumbing ----
    _wc_registered = False
    _wc_proc_ref = None   # keeps the wndproc alive after the first Bubble is GC'd

    def _make_window(self):
        wc_name = "WhisperTradBubble"
        hinstance = KERNEL32.GetModuleHandleW(None)
        wc = None
        if not type(self)._wc_registered:
            wndproc = ctypes.WINFUNCTYPE(
                ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)(
                lambda h, m, w, l: USER32.DefWindowProcW(h, m, w, l))
            type(self)._wc_proc_ref = wndproc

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
            wc.hInstance = hinstance
            cls_atom = USER32.RegisterClassExW(ctypes.byref(wc))
            if not cls_atom:
                raise ctypes.WinError(ctypes.get_last_error())
            type(self)._wc_registered = True

        style = self.WS_POPUP
        ex = self.WS_EX_TOPMOST | self.WS_EX_TOOLWINDOW | self.WS_EX_LAYERED
        hwnd = USER32.CreateWindowExW(
            ex, wc_name, "WhisperTrad", style,
            0, 0, 1, 1, None, None, hinstance, None)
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
            -self.font_size, 0, 0, 0, self.FONT_WEIGHT, 0, 0, 0,
            1, 0, 0, 0, 0, self.FONT_NAME)
        return hfont

# ---- icon geometry: returns coverage distance in px (positive = inside) ----
    def _mic_dist(self, x, y, s):
        # head + neck capsule
        cap = 0.13 * s - _segment_dist(x, y, 0.0, -0.20 * s, 0.0, 0.16 * s)
        # round head dome (distance to a point -> circle)
        dome = 0.14 * s - (x * x + (y + 0.20 * s) ** 2) ** 0.5
        # two bracket legs
        left = 0.05 * s - _segment_dist(x, y, -0.12 * s, 0.10 * s, -0.26 * s, 0.34 * s)
        right = 0.05 * s - _segment_dist(x, y, 0.12 * s, 0.10 * s, 0.26 * s, 0.34 * s)
        return max(cap, dome, left, right)

    def _check_dist(self, x, y, s):
        return max(
            0.08 * s - _segment_dist(x, y, -0.20 * s, 0.06 * s, -0.02 * s, 0.24 * s),
            0.08 * s - _segment_dist(x, y, -0.02 * s, 0.24 * s, 0.32 * s, -0.22 * s),
        )

    def _bolt_dist(self, x, y, s):
        pts = [(-0.16 * s, -0.30 * s), (0.10 * s, -0.30 * s), (0.02 * s, -0.06 * s),
               (0.20 * s, -0.06 * s), (-0.24 * s, 0.30 * s), (-0.12 * s, 0.04 * s),
               (-0.22 * s, 0.04 * s)]
        inside = False
        n = len(pts)
        for i in range(n):
            xi, yi = pts[i][0], pts[i][1]
            xj, yj = pts[(i + 1) % n][0], pts[(i + 1) % n][1]
            if (yi > y) != (yj > y):
                xint = xi + (y - yi) * (xj - xi) / (yj - yi)
                if xint > x:
                    inside = not inside
        return 1.0 if inside else -1.0

    # ---- static SDF helpers ----
    @staticmethod
    def _rr_sdf(gx, gy, cx, cy, hx, hy, rad):
        import math
        qx = abs(gx - cx) - (hx - rad)
        qy = abs(gy - cy) - (hy - rad)
        ox, oy = max(qx, 0.0), max(qy, 0.0)
        return math.hypot(ox, oy) + min(max(qx, qy), 0.0) - rad

    @staticmethod
    def _cov(d, aa=1.2):
        # d positive = outside; returns 1 inside, 0 outside, AA in between
        return min(1.0, max(0.0, 0.5 - d / aa))

    # ---- canvas size (body + shadow around it), per mode ----
    def _canvas_size(self, mode, text):
        if mode in ("recording", "processing", "error", "locked"):
            return self.BODY + self.SHADOW * 2, self.BODY + self.SHADOW * 2
        # text or done: pill whose width grows with label text
        tw, th = self._text_size(text)
        h = max(self.BODY, th) + self.PAD_Y * 2 + self.SHADOW * 2
        if mode == "done":
            w = self.ICON + self.ICON_GAP + tw + self.PAD_X * 2 + self.SHADOW * 2
        else:
            w = tw + self.PAD_X * 2 + self.SHADOW * 2
        return w, h

    # ---- raster to premultiplied BGRA buffer ----
    def _static(self, mode, cnv_w, cnv_h):
        """Build the body + shadow + icon once per mode; cached.

        Pure in the canvas dimensions: the cache key includes ``cnv_w/cnv_h``
        so the layer can never be reused for a different-size transition.
        """
        key = (mode, cnv_w, cnv_h)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        R = self.R
        cxc, cyc = cnv_w / 2.0, cnv_h / 2.0
        hw = (cnv_w - self.SHADOW * 2) / 2.0
        hh = (cnv_h - self.SHADOW * 2) / 2.0

        acol = self.CYAN
        body = self.IDLE_BODY
        is_icon = False
        if mode == "recording":
            body = self.REC_BODY; acol = self.CYAN; is_icon = True
        elif mode == "processing":
            body = self.PROC_BODY; acol = self.AMBER; is_icon = True
        elif mode == "locked":
            body = self.LOCKED_BODY; acol = self.VIOLET; is_icon = True
        elif mode == "done":
            body = self.DONE_BODY; acol = self.GREEN
        elif mode == "error":
            body = self.ERR_BODY; acol = self.RED; is_icon = True
        (r0, g0, b0), (r1, g1, b1) = body[:3], body[3:]

        icon_ccx = cxc
        if mode == "done":
            icon_ccx = self.SHADOW + self.PAD_X + self.ICON / 2.0
        icon_bx = icon_ccx - self.ICON / 2.0
        icon_by = cyc - self.ICON / 2.0

        buf = bytearray(cnv_w * cnv_h * 4)
        for y in range(cnv_h):
            t = y / cnv_h
            br = _lerp(r0, r1, t)
            bg = _lerp(g0, g1, t)
            bb = _lerp(b0, b1, t)
            for x in range(cnv_w):
                px = x + 0.5
                py = y + 0.5
                d = self._rr_sdf(px, py, cxc, cyc, hw, hh, R)
                cov = self._cov(d)
                idx = (y * cnv_w + x) * 4
                if cov <= 0:
                    sh = min(1.0, max(0.0, 1.0 - d / self.SHADOW)) * 0.55
                    if sh > 0:
                        a = int(sh * 255)
                        buf[idx] = 0; buf[idx + 1] = 0
                        buf[idx + 2] = 0; buf[idx + 3] = a
                    continue

                rp = int(br * cov); gp = int(bg * cov); bp = int(bb * cov)
                a = int(cov * 255)
                if (is_icon or mode == "done") and (
                        icon_bx <= px < icon_bx + self.ICON
                        and icon_by <= py < icon_by + self.ICON):
                    ixx = px - icon_ccx
                    iyy = py - cyc
                    if mode in ("recording", "processing", "locked"):
                        idist = self._mic_dist(ixx, iyy, self.ICON)
                    elif mode == "done":
                        idist = self._check_dist(ixx, iyy, self.ICON)
                    else:
                        idist = self._bolt_dist(ixx, iyy, self.ICON)
                    if idist > 0:
                        rp, gp, bp = acol
                        a = 255
                buf[idx] = bp & 255; buf[idx + 1] = gp & 255
                buf[idx + 2] = rp & 255; buf[idx + 3] = a & 255
        self._cache[key] = buf
        return buf

    def _render(self, mode, text, phase, shake, cnv_w, cnv_h):
        import math
        cxc, cyc = cnv_w / 2.0, cnv_h / 2.0
        R = self.R
        hw = (cnv_w - self.SHADOW * 2) / 2.0
        hh = (cnv_h - self.SHADOW * 2) / 2.0

        buf = bytearray(self._static(mode, cnv_w, cnv_h))  # cached static layer

        # error shake: nudge pixels horizontally
        if mode == "error" and shake:
            sox = int(round(shake * math.sin(2 * math.pi * phase * 6)))
            if sox:
                shbuf = bytearray(cnv_w * cnv_h * 4)
                step = cnv_w * 4
                for y in range(cnv_h):
                    base = y * step
                    for x in range(cnv_w):
                        srcx = x + sox
                        if 0 <= srcx < cnv_w:
                            s = base + srcx * 4
                            d = base + x * 4
                            shbuf[d] = buf[s]; shbuf[d + 1] = buf[s + 1]
                            shbuf[d + 2] = buf[s + 2]; shbuf[d + 3] = buf[s + 3]
                buf = shbuf

        if mode in ("recording", "processing", "locked"):
            pulse = 0.5 + 0.5 * math.sin(2 * math.pi * phase)
            ring_off = 1.4 + 4.3 * pulse
            ring_alpha = 0.55 + 0.35 * pulse
            acol = (self.CYAN if mode == "recording"
                    else self.AMBER if mode == "processing" else self.VIOLET)
            for y in range(cnv_h):
                for x in range(cnv_w):
                    px = x + 0.5
                    py = y + 0.5
                    d = self._rr_sdf(px, py, cxc, cyc, hw, hh, R)
                    if not (0.0 < d < ring_off + 10.0):
                        continue
                    dout = self._rr_sdf(px, py, cxc, cyc,
                                        hw + ring_off, hh + ring_off, R + ring_off)
                    ring_int = self._cov(dout, 2.0)
                    ring_ext = self._cov(d, 2.0)
                    ring = min(ring_int, 1.0 - ring_ext) * ring_alpha
                    if ring > 0:
                        idx = (y * cnv_w + x) * 4
                        r, g, b = buf[idx + 2], buf[idx + 1], buf[idx]
                        rr = int(_lerp(r, acol[0], ring))
                        gg = int(_lerp(g, acol[1], ring))
                        bb = int(_lerp(b, acol[2], ring))
                        a0 = buf[idx + 3]
                        buf[idx] = bb & 255; buf[idx + 1] = gg & 255
                        buf[idx + 2] = rr & 255
                        buf[idx + 3] = min(255, int(a0 + ring * 120)) & 255
        return buf, cnv_w, cnv_h

    def _overlay_text(self, buf, mode, text, cnv_w, cnv_h):
        """Draw the label text over the rendered body (done/text modes).

        GDI DrawTextW writes glyph pixels into a 32bpp DIB with the alpha byte
        set to 0, so a premultiplied UpdateLayeredWindow blend would make the
        characters transparent holes (the desktop shows through). Bake a real
        alpha channel instead: draw the text as white-on-transparent into a
        scratch layer, read the per-pixel coverage, then composite premultiplied
        text pixels over the body.  Returns a new buffer (buf is not mutated).
        """
        import struct as _st
        if mode not in ("done", "text") or not text:
            return buf
        hdc = USER32.GetDC(self._hwnd)
        mem = GDI32.CreateCompatibleDC(hdc)
        bi = _st.pack("<IiiHHIIiiII", 40, cnv_w, -cnv_h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        hbmp = GDI32.CreateDIBSection(hdc, bi, 0, ctypes.byref(bits), None, 0)
        old = GDI32.SelectObject(mem, hbmp)
        try:
            ctypes.memmove(bits, b"\x00" * (cnv_w * cnv_h * 4), cnv_w * cnv_h * 4)
            hfont = self._make_font(mem)
            oldf = GDI32.SelectObject(mem, hfont)
            GDI32.SetBkMode(mem, 1)  # TRANSPARENT
            GDI32.SetTextColor(mem, 0x00FFFFFF)  # white coverage mask
            tx = self.SHADOW + self.PAD_X + self.ICON + self.ICON_GAP if mode == "done" \
                else self.SHADOW
            tr = wt.RECT(tx, self.SHADOW + 4, cnv_w - self.SHADOW, cnv_h - self.SHADOW)
            USER32.DrawTextW(mem, text, -1, ctypes.byref(tr),
                             0x40 | 0x04 | 0x00000001)  # VCENTER|CENTER|SINGLELINE
            layer = (ctypes.c_ubyte * (cnv_w * cnv_h * 4)).from_address(bits.value)

            fg = self.GREEN if mode == "done" else self.FG
            out = bytearray(buf)
            for y in range(cnv_h):
                base = y * cnv_w * 4
                for x in range(cnv_w):
                    i = base + x * 4
                    cov = max(layer[i], layer[i + 1], layer[i + 2])
                    if cov <= 0:
                        continue
                    ia = 255 - cov
                    old_a = out[i + 3]
                    out[i] = (fg[2] * cov // 255) + out[i] * ia // 255      # B
                    out[i + 1] = (fg[1] * cov // 255) + out[i + 1] * ia // 255  # G
                    out[i + 2] = (fg[0] * cov // 255) + out[i + 2] * ia // 255  # R
                    out[i + 3] = cov + old_a * ia // 255
            GDI32.SelectObject(mem, oldf)
            GDI32.DeleteObject(hfont)
            return out
        finally:
            GDI32.SelectObject(mem, old)
            GDI32.DeleteObject(hbmp)
            GDI32.DeleteDC(mem)
            USER32.ReleaseDC(self._hwnd, hdc)

    # ---- window paint (draw buf into layered window, optional text) ----
    def _paint(self, snap):
        import struct
        with self._anim_lock:
            try:
                cnv_w, cnv_h = snap.cnv_w, snap.cnv_h
                buf, w, h = self._render(
                    snap.mode, snap.text, snap.phase, snap.shake, cnv_w, cnv_h)
                buf = self._overlay_text(buf, snap.mode, snap.text, cnv_w, cnv_h)
                hdc = USER32.GetDC(self._hwnd)
                mem = GDI32.CreateCompatibleDC(hdc)
                bi = struct.pack("<IiiHHIIiiII", 40, cnv_w, -cnv_h, 1, 32, 0, 0, 0, 0, 0, 0)
                bits = ctypes.c_void_p()
                hbmp = GDI32.CreateDIBSection(hdc, bi, 0, ctypes.byref(bits), None, 0)
                old = GDI32.SelectObject(mem, hbmp)
                try:
                    ctypes.memmove(bits, bytes(buf), len(buf))

                    bf = struct.pack("<BBBB", 0, 0, 255, 1)  # premultiplied
                    pt_src = wt.POINT(0, 0)
                    sz = wt.SIZE(cnv_w, cnv_h)
                    pt_dst = wt.POINT(snap.x, snap.y)
                    USER32.UpdateLayeredWindow(
                        self._hwnd, hdc, ctypes.byref(pt_dst), ctypes.byref(sz),
                        mem, ctypes.byref(pt_src), 0, bf, self.ULW_ALPHA)
                finally:
                    GDI32.SelectObject(mem, old)
                if hbmp:
                    GDI32.DeleteObject(hbmp)
                GDI32.DeleteDC(mem)
                USER32.ReleaseDC(self._hwnd, hdc)
            except Exception as e:
                log("bubble paint error: " + repr(e))

    # ---- snapshot: one lock guards every field the painter reads ----
    def _snapshot_locked(self):
        """Returns the fields the painter reads; caller must hold ``_anim_lock``."""
        return _BubbleSnap(self._mode, self._text, self._phase,
                           self._shake, self._cnv_w, self._cnv_h,
                           self._x, self._y)

    # ---- public state API ----
    def set_mode(self, mode, text="", hold_s=0):
        self._anim_stop.set()
        if self._hide_timer:
            self._hide_timer.cancel(); self._hide_timer = None
        with self._anim_lock:
            cnv_w, cnv_h = self._canvas_size(mode, text)
            self._mode = mode
            self._text = text
            self._phase = 0.0
            self._shake = 2.0 if mode == "error" else 0.0
            self._cnv_w, self._cnv_h = cnv_w, cnv_h
            self._x, self._y = _bubble_position(cnv_w, cnv_h)
            snap = self._snapshot_locked()
        # paint from the one consistent snapshot; _paint takes the lock itself
        self._paint(snap)
        x, y, cnv_w, cnv_h = snap.x, snap.y, snap.cnv_w, snap.cnv_h
        USER32.SetWindowPos(self._hwnd, HWND_TOPMOST,
                            x, y, cnv_w, cnv_h,
                            0x0002 | 0x0010)  # NOACTIVATE|SHOWWINDOW
        USER32.ShowWindow(self._hwnd, 4)  # SW_SHOWNOACTIVATE
        self._shown = True

        anim = mode in ("recording", "processing", "error", "locked")
        if anim:
            self._anim_stop.clear()
            self._anim_token += 1
            self._anim_thread = threading.Thread(
                target=self._anim_loop, args=(self._anim_token,), daemon=True)
            self._anim_thread.start()
        elif self._anim_thread is not None:
            self._anim_thread = None

        if hold_s and hold_s > 0:
            self._hide_timer = threading.Timer(hold_s, self.hide)
            self._hide_timer.daemon = True
            self._hide_timer.start()

    def _anim_loop(self, token):
        import time as _t
        while not self._anim_stop.is_set():
            _t.sleep(1.0 / 30.0)
            with self._anim_lock:
                if self._mode in ("recording", "processing", "locked"):
                    self._phase += 1.0 / 30.0
                else:  # error -> dampen shake
                    self._shake = max(0.0, self._shake - 2.0 / 30.0)
                snap = self._snapshot_locked()
            # a newer set_mode may have re-cleared the shared stop event:
            # the token bumps retire superseded loops
            if (self._anim_stop.is_set() or token != self._anim_token):
                break
            self._paint(snap)

    def hide(self):
        self._anim_stop.set()
        if self._hide_timer:
            self._hide_timer.cancel(); self._hide_timer = None
        if self._hwnd and self._shown:
            USER32.ShowWindow(self._hwnd, 0)
            self._shown = False

    def destroy(self):
        self._anim_stop.set()
        self.hide()
        if self._hwnd:
            USER32.DestroyWindow(self._hwnd)
            self._hwnd = None


def _bubble_position(w, h):
    """Place the bubble at the bottom-center of the primary screen."""
    cx = (USER32.GetSystemMetrics(0) - w) // 2  # SM_CXSCREEN
    cy = USER32.GetSystemMetrics(1) - h - 100    # SM_CYSCREEN, ~100px above bottom
    return max(0, cx), max(0, cy)


def bubble_mode(mode, text="", hold_s=0):
    if _bubble is not None:
        _bubble.set_mode(mode, text=text, hold_s=hold_s)


def bubble_hide():
    if _bubble is not None:
        _bubble.hide()


def notify(msg, accent=False, hold_s=2.5):
    log(msg)
    if _bubble is not None:
        _bubble.set_mode("text", text=msg, hold_s=hold_s)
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
            _tray_icon.BalloonTipText = "Recording" if _session is not None and _session.recording else "Idle"
            _tray_icon.ShowBalloonTip(500)
    except Exception:
        pass


# ---------------- Hotkey handling ----------------
def quit_app():
    """Cleanly exit: stop the tray icon and post WM_QUIT to the main loop."""
    if _tray_icon is not None:
        try:
            _tray_icon.stop()
        except Exception:
            pass
    if _main_thread_id is not None:
        USER32.PostThreadMessageW(_main_thread_id, WM_QUIT, 0, 0)


def handle_event(kind, vk):
    """Delegate one key event to the dictation controller.

    ``_controller`` is wired in ``main()``; before that (or without a hook) the
    event is ignored. Returns True when the key must be swallowed.
    """
    if _controller is not None:
        return _controller.handle_event(kind, vk)
    return False


def hook_proc(nCode, wParam, lParam):
    """Thin Win32 adapter: decode the event, then delegate to handle_event."""
    if nCode >= 0:
        kbd = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        vk = kbd.vkCode
        if wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
            kind = "down"
        elif wParam in (WM_KEYUP, WM_SYSKEYUP):
            kind = "up"
        else:
            kind = None
        if kind is not None and handle_event(kind, vk):
            return 1  # swallow so it doesn't reach the OS
    return USER32.CallNextHookEx(None, nCode, wParam, lParam)


# ---------------- Main ----------------

def open_settings_gui():
    """Open the settings window in-process on a dedicated GUI thread.

    The settings GUI (qfluentwidgets + QApplication) lives for the whole process
    on a daemon thread that imports settings_gui itself, so qfluentwidgets'
    module-level QObjects and the QApplication share one thread (mixing them
    across threads hard-crashes on open). The hotkey loop keeps running so
    dictation still works while the window is open. No subprocess, no python.exe.
    """
    global _settings_win
    with _settings_win_lock:
        if _settings_win is not None:
            return  # a settings window is already open
        _settings_win = threading.Event()
    try:
        _ensure_settings_gui()
        _settings_gui_reqs.put(("settings", paths.settings_file(), _settings_closed))
    except Exception as e:
        with _settings_win_lock:
            _settings_win = None
        log("open settings gui failed: " + repr(e))


def _settings_closed():
    """Called on the GUI thread when the settings window closes."""
    global _settings_win
    with _settings_win_lock:
        _settings_win = None


def open_log_viewer():
    """Open the debug log viewer on the settings-GUI thread (single instance)."""
    global _log_win
    with _settings_win_lock:
        if _log_win is not None:
            return  # a log viewer is already open
        _log_win = threading.Event()
    try:
        _ensure_settings_gui()
        _settings_gui_reqs.put(("log", paths.log_path(), _log_closed))
    except Exception as e:
        with _settings_win_lock:
            _log_win = None
        log("open log viewer failed: " + repr(e))


def _log_closed():
    """Called on the GUI thread when the log viewer window closes."""
    global _log_win
    with _settings_win_lock:
        _log_win = None


def _ensure_settings_gui():
    """Start the settings GUI thread once, then wait until it is booted."""
    global _settings_gui_thread, _settings_gui_boot_error
    with _settings_gui_lock:
        if (_settings_gui_thread is None
                or not _settings_gui_thread.is_alive()):
            _settings_gui_ready.clear()
            _settings_gui_boot_error = None
            _settings_gui_thread = threading.Thread(
                target=_settings_gui_boot, daemon=True,
                name="whispertrad-settings-gui")
            _settings_gui_thread.start()
    if not _settings_gui_ready.wait(20):
        raise RuntimeError("settings GUI did not start")
    if _settings_gui_boot_error is not None:
        raise _settings_gui_boot_error


def _settings_gui_boot():
    global _settings_gui_boot_error
    try:
        # Imported HERE, on the GUI thread, so qfluentwidgets' module-level
        # QObjects get this thread's affinity before the QApplication exists.
        import settings_gui
        settings_gui.serve(_settings_gui_reqs, _settings_gui_ready)
    except Exception as e:
        _settings_gui_boot_error = e
        _settings_gui_ready.set()
    finally:
        with _settings_win_lock:
            _settings_win = None
            _log_win = None


def _start_tray():
    """Optional pystray tray icon: 設定 / 暫停錄音 / 開啟 Debug Log / 退出.

    Without pystray/PIL (wrong interpreter — e.g. Python 3.14 next to the
    bat-pinned 3.10) the icon cannot exist and Settings would be unreachable,
    so the missing-dependency case is logged loudly instead of silently
    returning.
    """
    global _tray_icon
    try:
        import pystray
        from PIL import Image, ImageDraw
    except Exception as e:
        log("tray init failed: pystray/PIL unavailable %r "
            "-- no tray icon, Settings unreachable" % (e,))
        return
    try:
        img = Image.new("RGB", (64, 64), (34, 210, 255))
        d = ImageDraw.Draw(img)
        d.ellipse((16, 16, 48, 48), fill=(255, 255, 255))
        menu = pystray.Menu(
            pystray.MenuItem("設定", lambda: open_settings_gui()),
            pystray.MenuItem(
                lambda item: "恢復錄音" if _controller is not None and _controller.paused else "暫停錄音",
                lambda icon, item: (_controller.toggle_pause() if _controller is not None else None,
                                    icon.update_menu()),
                checked=lambda item: _controller is not None and _controller.paused,
            ),
            pystray.MenuItem("開啟 Debug Log", lambda: open_log_viewer()),
            pystray.MenuItem("退出", lambda: quit_app()),
        )
        icon = pystray.Icon("WhisperTrad", img, "WhisperTrad · "
                            + settings_mod.backend_label(current_settings()), menu)
        threading.Thread(target=icon.run, daemon=True).start()
        _tray_icon = icon
    except Exception as e:
        log("tray init failed: " + repr(e))


def _warmup_models():
    """Preload the current model so the first dictation skips the cold-load
    cost. Runs on its own startup daemon thread (the tray must not wait for
    it) and logs progress, so the debug log shows exactly what is loading
    and how long it took. Completion (or failure) is visibly notified: the
    ready notice doubles as the "safe to dictate" signal while warmup runs
    off-thread; a failure keeps the on-demand fallback and the traceback.
    With no local model at all (the fresh no-bundled-models state) the notice
    points at Settings → 模型管理 instead of a misleading 預載失敗."""
    cfg = current_settings()
    label = settings_mod.backend_label(cfg)
    log("Preloading model: %s ..." % label)
    t0 = time.time()
    try:
        _transcriber.warmup(cfg)
        elapsed = time.time() - t0
        log("Model ready in %.1fs — first dictation will be fast."
            % elapsed)
        notify("模型就緒 · %s · %.1f秒" % (label, elapsed), hold_s=4)
    except Exception as e:
        if not settings_mod.has_local_model(cfg):
            log("no local model installed (%r); pointing the user at "
                "Settings -> 模型管理" % (e,))
            log("warmup traceback:\n" + traceback.format_exc())
            notify("未有模型 · 去設定 → 模型管理下載 · %s" % label, hold_s=6)
            return
        notify("模型預載失敗 · 首次聽寫會即場載入 · %s" % label, hold_s=5)
        log("Model preload FAILED: %r (first dictation will load on demand)"
            % (e,))
        log("warmup failed: " + repr(e))
        log("warmup traceback:\n" + traceback.format_exc())


def _set_dpi_aware():
    """Declare per-monitor V2 DPI awareness up front.

    Without this the process runs DPI-unaware and Windows *virtualizes* the
    bubble (a 35px body renders at 2x on a 200% monitor). Opening the settings
    GUI then constructs a QApplication, which flips the whole process to
    per-monitor-aware; the fixed-pixel bubble is no longer virtualized and
    visibly halves in size. Declaring awareness before any window + scaling the
    bubble metrics keeps it stable whether or not the settings GUI is opened.
    """
    try:
        DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)
        USER32.SetProcessDpiAwarenessContext(
            DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
    except Exception as e:
        log("SetProcessDpiAwarenessContext failed: " + repr(e))


def main():
    global _balloon_available, _tray_icon, _gesture
    global _transcriber, _session, _bubble, _main_thread_id
    global _controller, _cfg_store

    _main_thread_id = KERNEL32.GetCurrentThreadId()

    # No console in a windowed build: send everything to app.log instead.
    out, err = redirect_stdio(paths.log_path())
    sys.stdout, sys.stderr = out, err
    install_excepthooks(log)

    _set_dpi_aware()

    # Single-instance guard, first thing: before the settings store opens and
    # before any transcriber or warmup work, so a duplicate launch can never
    # touch the model pool or settings.json. On duplication we ping the live
    # instance (it answers with the already-running bubble) and exit silently.
    guard = instance.SingleInstance()
    if not guard.acquire():
        log("another WhisperTrad instance is running; pinging it, exiting")
        guard.signal_alive()
        return
    guard.on_signal(lambda: notify("已經喺度行緊 · WhisperTrad", hold_s=4))

    # Open the settings store before anything reads settings, so the hook,
    # warmup and tray all share one validated snapshot. The banner names the
    # live file: dev root and frozen user-root each self-identify by path.
    settings_path = os.path.abspath(paths.settings_file())
    _cfg_store = config_store.start(settings_path)
    log("settings: " + settings_path)
    log(build_stamp.banner_line(paths.build_stamp_file()))

    _transcriber = Transcriber(settings_mod, log=log)

    # Tray before model load, load off the main thread: a 40s CUDA preload
    # used to sit between the double-click and anything visible (no tray, no
    # hotkey), so the app looked dead and relaunching killed the in-flight
    # load. The pool lock in Transcriber makes a dictation racing the warmup
    # share the single load instead of starting a second one.
    _start_tray()
    threading.Thread(target=_warmup_models, name="model-warmup",
                     daemon=True).start()

    _session = Session(
        recorder=audio_io.Recorder(log=log),
        transcriber=_transcriber,
        converter=converter,
        deliver=delivery.Delivery(log=log).deliver,
        settings_getter=current_settings,
        recording_params=settings_mod.recording_params,
        should_convert=settings_mod.should_convert,
        delivery_mode=settings_mod.delivery_mode,
        log=log,
        bubble=bubble_mode,
        hide_bubble=bubble_hide,
        wav_scratch=paths.wav_scratch(),
    )

    _gesture = GestureDetector(
        schedule=_timer_schedule,
        cancel=_timer_cancel,
        now=time.monotonic,
        on_press=lambda: _session.start(),
        on_hold=lambda: bubble_mode("recording") if _session.recording else None,
        on_release_stop=lambda: _session.stop_and_deliver(),
        on_tap_alone=lambda: _session.discard(),
        on_double_tap=lambda: _controller.enter_locked(),
        on_locked_stop=lambda: _session.stop_and_deliver(),
    )

    _controller = _controller_mod.DictationController(
        session=_session,
        gesture=_gesture,
        settings_getter=current_settings,
        notify=notify,
        bubble=bubble_mode,
        log=log,
    )

    # floating status bubble (Wispr Flow style). The opening status is a
    # loading state — the model is still preloading off-thread; the truthful
    # "模型就緒" notice comes from _warmup_models when the load lands.
    try:
        _bubble = Bubble(font_size=11)
        notify("載入模型中… · " + settings_mod.backend_label(current_settings()),
               accent=True, hold_s=4)
    except Exception as e:
        log("bubble init failed: " + repr(e))
        _bubble = None

    hook_proc_cb = LowLevelKeyboardProc(hook_proc)
    global _hook_cb_ref
    _hook_cb_ref = hook_proc_cb
    hook = USER32.SetWindowsHookExW(WH_KEYBOARD_LL, hook_proc_cb, None, 0)
    if not hook:
        log("SetWindowsHookEx failed: " + str(ctypes.get_last_error()))
        return
    log("WhisperTrad running. Press Ctrl+Win to talk.")
    log("Model: " + settings_mod.backend_label(current_settings()))
    log("Hook: " + hex(hook))

    msg = wt.MSG()
    while USER32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        USER32.TranslateMessage(ctypes.byref(msg))
        USER32.DispatchMessageW(ctypes.byref(msg))

    USER32.UnhookWindowsHookEx(hook)


if __name__ == "__main__":
    main()
