# bubble.py - always-on-top rounded floating status bubble (Wispr Flow style).
#
# Pure Win32 layered window, per-pixel alpha compositing, no GPU required.
# State is conveyed purely by colour + animation (no persistent text except the
# "已貼入" confirmation). Rasterised into a 32bpp premultiplied BGRA DIB with a
# smooth drop shadow, antialiased Signed Distance Field (SDF) vector icons, and
# an anti-aliased text overlay with baked alpha.
#
# Thread safety: one lock (_anim_lock) guards every field the painter reads,
# captured together into an immutable _BubbleSnap so rendered frames never mix
# state across mode transitions.
import collections
import ctypes
import ctypes.wintypes as wt
import math
import struct
import threading
import time

# ---------------- Win32 constants and prototypes ----------------
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_POPUP = 0x80000000
ULW_ALPHA = 0x00000002
HWND_TOPMOST = ctypes.c_void_p(-1).value

USER32 = ctypes.WinDLL("user32", use_last_error=True)
KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
GDI32 = ctypes.WinDLL("gdi32", use_last_error=True)

KERNEL32.GetModuleHandleW.restype = wt.HMODULE
KERNEL32.GetModuleHandleW.argtypes = [wt.LPCWSTR]

GDI32.CreateDIBSection.restype = wt.HBITMAP
GDI32.CreateDIBSection.argtypes = [
    wt.HDC, wt.LPVOID, wt.UINT,
    ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
GDI32.DeleteObject.argtypes = [wt.HGDIOBJ]
GDI32.DeleteObject.restype = wt.BOOL
GDI32.CreateCompatibleDC.argtypes = [wt.HDC]
GDI32.CreateCompatibleDC.restype = wt.HDC
GDI32.DeleteDC.argtypes = [wt.HDC]
GDI32.DeleteDC.restype = wt.BOOL
GDI32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
GDI32.SelectObject.restype = wt.HGDIOBJ
GDI32.CreateFontW.restype = wt.HFONT
GDI32.SetBkMode.argtypes = [wt.HDC, ctypes.c_int]
GDI32.SetBkMode.restype = ctypes.c_int
GDI32.SetTextColor.argtypes = [wt.HDC, wt.COLORREF]
GDI32.SetTextColor.restype = wt.COLORREF

USER32.RegisterClassExW.restype = wt.ATOM
USER32.CreateWindowExW.restype = wt.HWND
USER32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
USER32.GetDC.restype = wt.HDC
USER32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
USER32.ReleaseDC.restype = ctypes.c_int
USER32.GetDpiForSystem.restype = wt.UINT
USER32.GetSystemMetrics.argtypes = [ctypes.c_int]
USER32.GetSystemMetrics.restype = ctypes.c_int
USER32.DrawTextW.argtypes = [
    wt.HDC, wt.LPCWSTR, ctypes.c_int,
    ctypes.POINTER(wt.RECT), wt.UINT]
USER32.DrawTextW.restype = ctypes.c_int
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
USER32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
USER32.DefWindowProcW.restype = ctypes.c_ssize_t
USER32.SetProcessDpiAwarenessContext.restype = ctypes.c_long
USER32.SetProcessDpiAwarenessContext.argtypes = [wt.HANDLE]


def set_dpi_aware():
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
    except Exception:
        pass


# ---------------- Math and Geometry helpers ----------------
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
    "_BubbleSnap", "mode text phase shake level elapsed preview cnv_w cnv_h x y")


def _format_timer(elapsed_s):
    secs = max(0, int(elapsed_s))
    return "%02d:%02d" % (secs // 60, secs % 60)


def bubble_position(w, h):
    """Place the bubble at the bottom-center of the primary screen."""
    cx = (USER32.GetSystemMetrics(0) - w) // 2  # SM_CXSCREEN
    cy = USER32.GetSystemMetrics(1) - h - 100    # SM_CYSCREEN, ~100px above bottom
    return max(0, cx), max(0, cy)


class Bubble:
    """Always-on-top rounded mic bubble (Wispr Flow style).

    States: recording / processing (pulsing halo), done (green check + text),
    error (red), generic text pill. Pure Win32 layered window; the whole thing
    is rasterised into a 32bpp premultiplied DIB with a smooth shadow, then
    blended with UpdateLayeredWindow. Small canvas so re-rendering per frame
    for the pulse animation is cheap (target ~30fps during animation only).
    """

    WS_EX_TOPMOST = WS_EX_TOPMOST
    WS_EX_TOOLWINDOW = WS_EX_TOOLWINDOW
    WS_EX_LAYERED = WS_EX_LAYERED
    WS_POPUP = WS_POPUP
    ULW_ALPHA = ULW_ALPHA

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

    # ---- window plumbing ----
    _wc_registered = False
    _wc_proc_ref = None   # keeps the wndproc alive after the first Bubble is GC'd

    def __init__(self, font_size=11, log=None):
        self._log = log or (lambda msg: None)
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
        self.METER_W = int(round(46 * self._scale))
        self.METER_H = max(3, int(round(5 * self._scale)))
        self.TIMER_W = int(round(42 * self._scale))
        self.PREVIEW_GAP = int(round(6 * self._scale))
        self.PREVIEW_MAX_W = int(round(440 * self._scale))
        self._hwnd = None
        self._shown = False
        self._hide_timer = None
        self._anim_thread = None
        self._anim_token = 0
        self._anim_stop = threading.Event()
        self._anim_lock = threading.Lock()
        self._phase = 0.0
        self._shake = 0.0
        self._level = 0.0
        self._level_getter = None
        self._rec_start = None
        self._preview_text = ""
        self._mode = "text"
        self._text = ""
        self._cnv_w = 0
        self._cnv_h = 0
        self._x = 0
        self._y = 0
        self._cache = {}
        self._make_window()

    def _make_window(self):
        wc_name = "WhisperTradBubble"
        hinstance = KERNEL32.GetModuleHandleW(None)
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
        qx = abs(gx - cx) - (hx - rad)
        qy = abs(gy - cy) - (hy - rad)
        ox, oy = max(qx, 0.0), max(qy, 0.0)
        return math.hypot(ox, oy) + min(max(qx, qy), 0.0) - rad

    @staticmethod
    def _cov(d, aa=1.2):
        # d positive = outside; returns 1 inside, 0 outside, AA in between
        return min(1.0, max(0.0, 0.5 - d / aa))

    # ---- canvas size (body + shadow around it), per mode ----
    def _meter_pill_size(self):
        pw = (self.PAD_X + self.ICON + self.ICON_GAP + self.METER_W
              + self.ICON_GAP + self.TIMER_W + self.PAD_X)
        return pw, self.BODY

    def _fit_preview_text(self, text):
        if not text:
            return ""
        text = " ".join(text.split())
        max_tw = max(40, self.PREVIEW_MAX_W - self.PAD_X * 2)
        tw, _ = self._text_size(text)
        if tw <= max_tw:
            return text
        # Keep the latest spoken tail visible inside the caption pill.
        lo, hi = 1, len(text)
        best = "…"
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = "…" + text[-mid:]
            cw, _ = self._text_size(cand)
            if cw <= max_tw:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        return best

    def _pill_geometry(self, mode, cnv_w, cnv_h):
        if mode in ("recording", "locked"):
            pw, ph = self._meter_pill_size()
            px0 = (cnv_w - pw) / 2.0
            py0 = cnv_h - self.SHADOW - ph
            return px0, py0, pw, ph
        pw = cnv_w - self.SHADOW * 2
        ph = cnv_h - self.SHADOW * 2
        return float(self.SHADOW), float(self.SHADOW), float(pw), float(ph)

    def _canvas_size(self, mode, text, preview=""):
        if mode in ("processing", "error"):
            return self.BODY + self.SHADOW * 2, self.BODY + self.SHADOW * 2
        if mode in ("recording", "locked"):
            pw, ph = self._meter_pill_size()
            if not preview:
                return pw + self.SHADOW * 2, ph + self.SHADOW * 2
            tw, th = self._text_size(preview)
            cap_w = min(self.PREVIEW_MAX_W, tw + self.PAD_X * 2)
            cap_h = max(self.BODY - int(round(6 * self._scale)),
                        th + self.PAD_Y * 2)
            return (max(pw, cap_w) + self.SHADOW * 2,
                    cap_h + self.PREVIEW_GAP + ph + self.SHADOW * 2)
        # text or done: pill whose width grows with label text
        tw, th = self._text_size(text)
        h = max(self.BODY, th) + self.PAD_Y * 2 + self.SHADOW * 2
        if mode == "done":
            w = self.ICON + self.ICON_GAP + tw + self.PAD_X * 2 + self.SHADOW * 2
        else:
            w = tw + self.PAD_X * 2 + self.SHADOW * 2
        return w, h

    # ---- raster to premultiplied BGRA buffer ----
    def _static(self, mode, cnv_w, cnv_h, has_preview=False):
        """Build the body + shadow + icon once per mode; cached.

        Pure in the canvas dimensions: the cache key includes ``cnv_w/cnv_h``
        and ``has_preview`` so layers never bleed across transitions.
        """
        key = (mode, cnv_w, cnv_h, bool(has_preview))
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        R = self.R
        px0, py0, pw, ph = self._pill_geometry(mode, cnv_w, cnv_h)
        cxc, cyc = px0 + pw / 2.0, py0 + ph / 2.0
        hw, hh = pw / 2.0, ph / 2.0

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
        elif mode in ("recording", "locked"):
            icon_ccx = px0 + self.PAD_X + self.ICON / 2.0
        icon_bx = icon_ccx - self.ICON / 2.0
        icon_by = cyc - self.ICON / 2.0

        cap_h = max(0.0, py0 - self.PREVIEW_GAP - self.SHADOW) if (
            has_preview and mode in ("recording", "locked")) else 0.0
        cap_cy = self.SHADOW + cap_h / 2.0
        cap_hw = (cnv_w - self.SHADOW * 2) / 2.0
        cap_hh = cap_h / 2.0
        cap_r = min(float(self.R), cap_hh) if cap_h > 0 else 0.0
        (cr0, cg0, cb0), (cr1, cg1, cb1) = self.IDLE_BODY[:3], self.IDLE_BODY[3:]

        buf = bytearray(cnv_w * cnv_h * 4)
        for y in range(cnv_h):
            t = (y - py0) / ph if ph else 0.0
            t = min(1.0, max(0.0, t))
            br = _lerp(r0, r1, t)
            bg = _lerp(g0, g1, t)
            bb = _lerp(b0, b1, t)
            in_cap_band = cap_h > 0 and y < py0 - self.PREVIEW_GAP / 2.0
            if in_cap_band:
                ct = min(1.0, max(0.0, (y - self.SHADOW) / cap_h))
                cbr = _lerp(cr0, cr1, ct)
                cbg = _lerp(cg0, cg1, ct)
                cbb = _lerp(cb0, cb1, ct)
            for x in range(cnv_w):
                px = x + 0.5
                py = y + 0.5
                idx = (y * cnv_w + x) * 4
                if in_cap_band:
                    d = self._rr_sdf(px, py, cnv_w / 2.0, cap_cy,
                                     cap_hw, cap_hh, cap_r)
                    cov = self._cov(d)
                    if cov <= 0:
                        sh = min(1.0, max(0.0, 1.0 - d / self.SHADOW)) * 0.5
                        if sh > 0:
                            buf[idx + 3] = int(sh * 255)
                        continue
                    rp = int(cbr * cov); gp = int(cbg * cov); bp = int(cbb * cov)
                    a = int(cov * 255)
                    buf[idx] = bp & 255; buf[idx + 1] = gp & 255
                    buf[idx + 2] = rp & 255; buf[idx + 3] = a & 255
                    continue

                d = self._rr_sdf(px, py, cxc, cyc, hw, hh, R)
                cov = self._cov(d)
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

    def _draw_level_bar(self, buf, cnv_w, cnv_h, mode, level):
        px0, py0, pw, ph = self._pill_geometry(mode, cnv_w, cnv_h)
        bx0 = px0 + self.PAD_X + self.ICON + self.ICON_GAP
        bcy = py0 + ph / 2.0
        track_cx = bx0 + self.METER_W / 2.0
        track_hw = self.METER_W / 2.0
        track_hh = self.METER_H / 2.0
        track_r = track_hh
        lvl = min(1.0, max(0.0, float(level)))
        fill_w = max(float(self.METER_H), self.METER_W * max(0.03, lvl))
        fill_hw = fill_w / 2.0
        fill_cx = bx0 + fill_hw
        acol = self.CYAN if mode == "recording" else self.VIOLET
        fill_opacity = 0.35 if lvl < 0.04 else 1.0

        y_min = max(0, int(bcy - track_hh - 2))
        y_max = min(cnv_h, int(bcy + track_hh + 3))
        x_min = max(0, int(bx0 - 2))
        x_max = min(cnv_w, int(bx0 + self.METER_W + 3))
        for y in range(y_min, y_max):
            py = y + 0.5
            for x in range(x_min, x_max):
                px = x + 0.5
                dt = self._rr_sdf(px, py, track_cx, bcy, track_hw, track_hh, track_r)
                tcov = self._cov(dt, 1.0)
                if tcov <= 0:
                    continue
                idx = (y * cnv_w + x) * 4
                # Soft translucent track
                ta = tcov * 0.16
                b = buf[idx]; g = buf[idx + 1]; r = buf[idx + 2]
                r = int(_lerp(r, 255, ta))
                g = int(_lerp(g, 255, ta))
                b = int(_lerp(b, 255, ta))
                # Active fill inside the track
                df = self._rr_sdf(px, py, fill_cx, bcy, fill_hw, track_hh, track_r)
                fcov = min(tcov, self._cov(df, 1.0)) * fill_opacity
                if fcov > 0:
                    r = int(_lerp(r, acol[0], fcov))
                    g = int(_lerp(g, acol[1], fcov))
                    b = int(_lerp(b, acol[2], fcov))
                buf[idx] = b & 255
                buf[idx + 1] = g & 255
                buf[idx + 2] = r & 255
                buf[idx + 3] = 255

    def _render(self, mode, text, phase, shake, cnv_w, cnv_h,
                level=0.0, elapsed=0.0, preview=""):
        px0, py0, pw, ph = self._pill_geometry(mode, cnv_w, cnv_h)
        cxc, cyc = px0 + pw / 2.0, py0 + ph / 2.0
        R = self.R
        hw, hh = pw / 2.0, ph / 2.0
        has_preview = bool(preview) and mode in ("recording", "locked")

        buf = bytearray(self._static(mode, cnv_w, cnv_h, has_preview=has_preview))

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
            lvl = min(1.0, max(0.0, float(level)))
            if mode in ("recording", "locked"):
                pulse = 0.5 + 0.5 * math.sin(2 * math.pi * phase)
                ring_off = 1.4 + 2.8 * max(lvl, pulse * 0.45)
                ring_alpha = 0.38 + 0.48 * max(lvl, pulse * 0.4)
            else:
                pulse = 0.5 + 0.5 * math.sin(2 * math.pi * phase)
                ring_off = 1.4 + 4.3 * pulse
                ring_alpha = 0.55 + 0.35 * pulse
            acol = (self.CYAN if mode == "recording"
                    else self.AMBER if mode == "processing" else self.VIOLET)
            y_min = max(0, int(py0 - ring_off - 4))
            y_max = min(cnv_h, int(py0 + ph + ring_off + 5))
            x_min = max(0, int(px0 - ring_off - 4))
            x_max = min(cnv_w, int(px0 + pw + ring_off + 5))
            for y in range(y_min, y_max):
                py = y + 0.5
                for x in range(x_min, x_max):
                    px = x + 0.5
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

        if mode in ("recording", "locked"):
            self._draw_level_bar(buf, cnv_w, cnv_h, mode, level)
        return buf, cnv_w, cnv_h

    def _overlay_text(self, buf, mode, text, cnv_w, cnv_h,
                      elapsed=0.0, preview=""):
        """Draw the label text over the rendered body (done/text/recording/locked).

        GDI DrawTextW writes glyph pixels into a 32bpp DIB with the alpha byte
        set to 0, so a premultiplied UpdateLayeredWindow blend would make the
        characters transparent holes (the desktop shows through). Bake a real
        alpha channel instead: draw the text as white-on-transparent into a
        scratch layer, read the per-pixel coverage, then composite premultiplied
        text pixels over the body. Returns a new buffer (buf is not mutated).
        """
        is_meter = mode in ("recording", "locked")
        if not is_meter and (mode not in ("done", "text") or not text):
            return buf
        hdc = USER32.GetDC(self._hwnd)
        mem = GDI32.CreateCompatibleDC(hdc)
        bi = struct.pack("<IiiHHIIiiII", 40, cnv_w, -cnv_h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        hbmp = GDI32.CreateDIBSection(hdc, bi, 0, ctypes.byref(bits), None, 0)
        old = GDI32.SelectObject(mem, hbmp)
        try:
            ctypes.memmove(bits, b"\x00" * (cnv_w * cnv_h * 4), cnv_w * cnv_h * 4)
            hfont = self._make_font(mem)
            oldf = GDI32.SelectObject(mem, hfont)
            GDI32.SetBkMode(mem, 1)  # TRANSPARENT
            GDI32.SetTextColor(mem, 0x00FFFFFF)  # white coverage mask
            flags = 0x04 | 0x01 | 0x20  # VCENTER|SINGLELINE
            if is_meter:
                px0, py0, pw, ph = self._pill_geometry(mode, cnv_w, cnv_h)
                tx0 = int(px0 + self.PAD_X + self.ICON + self.ICON_GAP
                          + self.METER_W + self.ICON_GAP)
                tx1 = int(px0 + pw - self.PAD_X)
                tr = wt.RECT(tx0, int(py0), tx1, int(py0 + ph))
                USER32.DrawTextW(mem, _format_timer(elapsed), -1,
                                 ctypes.byref(tr), 0x01 | 0x04 | 0x20)
                if preview:
                    cap_h = max(0, int(py0 - self.PREVIEW_GAP - self.SHADOW))
                    pr = wt.RECT(self.SHADOW + self.PAD_X, self.SHADOW,
                                 cnv_w - self.SHADOW - self.PAD_X,
                                 self.SHADOW + cap_h)
                    USER32.DrawTextW(mem, preview, -1, ctypes.byref(pr),
                                     0x01 | 0x04 | 0x20 | 0x0800)  # NOPREFIX
            else:
                tx = self.SHADOW + self.PAD_X + self.ICON + self.ICON_GAP if mode == "done" \
                    else self.SHADOW + self.PAD_X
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
                    out[i] = (fg[2] * cov // 255) + out[i] * ia // 255          # B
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
        with self._anim_lock:
            try:
                cnv_w, cnv_h = snap.cnv_w, snap.cnv_h
                buf, w, h = self._render(
                    snap.mode, snap.text, snap.phase, snap.shake, cnv_w, cnv_h,
                    level=snap.level, elapsed=snap.elapsed, preview=snap.preview)
                buf = self._overlay_text(
                    buf, snap.mode, snap.text, cnv_w, cnv_h,
                    elapsed=snap.elapsed, preview=snap.preview)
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
                self._log("bubble paint error: " + repr(e))

    # ---- snapshot: one lock guards every field the painter reads ----
    def _snapshot_locked(self):
        """Returns the fields the painter reads; caller must hold ``_anim_lock``."""
        elapsed = 0.0
        if self._rec_start is not None and self._mode in ("recording", "locked"):
            elapsed = max(0.0, time.monotonic() - self._rec_start)
        return _BubbleSnap(self._mode, self._text, self._phase,
                           self._shake, self._level, elapsed,
                           self._preview_text, self._cnv_w, self._cnv_h,
                           self._x, self._y)

    # ---- public state API ----
    def set_level_getter(self, getter):
        """Attach a zero-arg callable returning the live mic level in [0, 1]."""
        self._level_getter = getter

    def set_preview(self, text):
        """Update the live preview caption while recording/locked (no reset)."""
        with self._anim_lock:
            if self._mode not in ("recording", "locked") or not self._shown:
                return
            fitted = self._fit_preview_text(text)
            if fitted == self._preview_text:
                return
            self._preview_text = fitted
            cnv_w, cnv_h = self._canvas_size(self._mode, self._text, fitted)
            self._cnv_w, self._cnv_h = cnv_w, cnv_h
            self._x, self._y = bubble_position(cnv_w, cnv_h)
            snap = self._snapshot_locked()
        self._paint(snap)
        USER32.SetWindowPos(self._hwnd, HWND_TOPMOST,
                            snap.x, snap.y, snap.cnv_w, snap.cnv_h,
                            0x0002 | 0x0010)  # NOACTIVATE|SHOWWINDOW

    def set_mode(self, mode, text="", hold_s=0):
        self._anim_stop.set()
        if self._hide_timer:
            self._hide_timer.cancel()
            self._hide_timer = None
        with self._anim_lock:
            is_rec = mode in ("recording", "locked")
            preview = self._fit_preview_text(text) if (is_rec and text) else ""
            cnv_w, cnv_h = self._canvas_size(mode, text, preview=preview)
            self._mode = mode
            self._text = text
            self._preview_text = preview
            self._phase = 0.0
            self._shake = 2.0 if mode == "error" else 0.0
            if is_rec:
                self._rec_start = time.monotonic()
                self._level = 0.0
            else:
                self._rec_start = None
                self._level = 0.0
            self._cnv_w, self._cnv_h = cnv_w, cnv_h
            self._x, self._y = bubble_position(cnv_w, cnv_h)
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
        while not self._anim_stop.is_set():
            time.sleep(1.0 / 30.0)
            live_level = None
            getter = self._level_getter
            if getter is not None:
                try:
                    live_level = min(1.0, max(0.0, float(getter())))
                except Exception:
                    live_level = 0.0
            with self._anim_lock:
                if self._mode in ("recording", "processing", "locked"):
                    self._phase += 1.0 / 30.0
                    if live_level is not None and self._mode in ("recording", "locked"):
                        self._level = live_level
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
            self._hide_timer.cancel()
            self._hide_timer = None
        with self._anim_lock:
            self._preview_text = ""
            self._rec_start = None
            self._level = 0.0
        if self._hwnd and self._shown:
            USER32.ShowWindow(self._hwnd, 0)
            self._shown = False

    def destroy(self):
        self._anim_stop.set()
        self.hide()
        if self._hwnd:
            USER32.DestroyWindow(self._hwnd)
            self._hwnd = None
