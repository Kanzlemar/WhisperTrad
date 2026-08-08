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
VK_MENU = 0x12
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_SHIFT = 0x10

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
USER32.GetSystemMetrics.argtypes = [ctypes.c_int]
USER32.GetSystemMetrics.restype = ctypes.c_int
USER32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
USER32.DefWindowProcW.restype = ctypes.c_ssize_t

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
WAV_SCRATCH = os.path.join(MODULE_DIR, "_tmp.wav")
LOG_PATH = os.path.join(MODULE_DIR, "app.log")
SETTINGS_PATH = os.path.join(MODULE_DIR, "settings.json")
CONVERTER_SCRIPT = os.path.join(MODULE_DIR, "converter.py")

import settings as settings_mod
from gestures import GestureDetector

_hotkey_state = {"ctrl": False, "alt": False, "shift": False, "win": False}


def current_settings():
    """Cold-read the settings file each call (no shared in-memory state)."""
    return settings_mod.get_settings(SETTINGS_PATH)


def log(msg):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S") + " " + msg + "\n")
    except Exception:
        pass


# ---------------- Recorder ----------------
def _resolve_input_device(device):
    """Map a settings device value to a single sounddevice index, or None.

    sounddevice rejects an ambiguous name that matches several host APIs
    (MME / DirectSound / WASAPI / WDM-KS all share a base name). Resolve it
    deterministically: accept an index, unique name, otherwise pick the WASAPI
    variant. ``None``/``"default"`` means the system default input.
    """
    import sounddevice as sd
    if not device or device == "default":
        return None
    try:
        idx = int(device)
        if 0 <= idx < len(sd.query_devices()):
            return idx
    except (TypeError, ValueError):
        pass
    norm = str(device).lower()
    devs = sd.query_devices()
    cand = [i for i, d in enumerate(devs)
            if d["max_input_channels"] > 0 and norm in d["name"].lower()]
    if not cand:
        return None
    if len(cand) == 1:
        return cand[0]
    try:
        apis = sd.query_hostapis()
    except Exception:
        apis = []
    for i in cand:
        if "wasapi" in apis[devs[i]["hostapi"]]["name"].lower():
            return i
    return cand[0]


class Recorder:
    def __init__(self, sample_rate=16000, device="default"):
        self.sample_rate = sample_rate
        self.device = device
        self._chunks = []
        self._stream = None
        self._lock = threading.Lock()

    def start(self):
        import sounddevice as sd
        self._chunks = []
        device = _resolve_input_device(self.device)

        def cb(indata, frames, t, status):
            with self._lock:
                self._chunks.append(indata.copy())

        try:
            self._stream = sd.InputStream(
                device=device,
                samplerate=self.sample_rate, channels=1, dtype="float32", callback=cb)
        except Exception:
            if device is None:
                raise
            log("recorder device %r failed at %dHz, falling back to default"
                % (device, self.sample_rate))
            device = None
            self._stream = sd.InputStream(
                device=device,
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
_whisper_models = {}  # (source, device, compute_type) -> faster-whisper model
_sensevoice = None
_LAST_BACKEND = None  # which engine actually served the last transcription
_LAST_PRESET = None   # display label of the preset that served the last one

_BACKEND_LABELS = {
    "whisper": "faster-whisper",
    "sensevoice": "SenseVoice",
}


def _backend_detail():
    """Human-readable string describing the currently configured model."""
    cfg = current_settings()
    preset = cfg["model"].get("preset", settings_mod.DEFAULT_PRESET)
    engine, source, device, compute_type = settings_mod.preset_params(cfg)
    if engine == "funasr":
        return "SenseVoiceSmall (%s %s)" % (device, compute_type)
    if engine == "auto":
        return "Auto · SenseVoiceSmall + faster-whisper (%s %s)" % (device, compute_type)
    label = settings_mod.preset_label(preset)
    local = " · local" if os.path.isabs(source) else ""
    return "%s (%s %s%s)" % (label, device, compute_type, local)


_NVIDIA_BINS = [
    os.path.join(sys.base_prefix, "Lib", "site-packages", "nvidia", "cublas", "bin"),
    os.path.join(sys.base_prefix, "Lib", "site-packages", "nvidia", "cudnn", "bin"),
    os.path.join(sys.base_prefix, "Lib", "site-packages", "nvidia", "cuda_nvrtc", "bin"),
]


def _load_whisper(source, device, compute_type):
    """Build or fetch the cached faster-whisper model for (source, device, ct).

    `source` is an HF size string or an absolute CTranslate2 checkpoint dir.
    A missing local dir falls back to `small` so dictation never bricks.
    """
    model = _whisper_models.get((source, device, compute_type))
    if model is not None:
        return model
    import faster_whisper
    for _d in _NVIDIA_BINS:
        if os.path.isdir(_d):
            os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")
    from faster_whisper import WhisperModel
    model_src = settings_mod.resolve_whisper_source(source)
    if model_src != source:
        log("CT2 weights missing at %s, falling back to faster-whisper small — "
            "run tools/convert_whisper_models.py %s to fix" % (source, os.path.basename(source)))
    model = WhisperModel(model_src, device=device, compute_type=compute_type)
    _whisper_models[(source, device, compute_type)] = model
    return model


def get_model():
    """Legacy single-handle accessor: the whisper model for current preset."""
    _, source, device, compute_type = settings_mod.preset_params(current_settings())
    return _load_whisper(source, device, compute_type)


def _whisper_label(source):
    """Display label for a whisper preset's source (size string or CT2 dir)."""
    if isinstance(source, str) and os.path.isabs(source):
        return "Whisper " + os.path.basename(source).replace("-", " ")
    return "Whisper " + str(source)


def _map_sense_lang(cfg_lang):
    """Map WhisperTrad language setting -> SenseVoice language token."""
    if not cfg_lang or cfg_lang in ("auto", "yue", "en"):
        return cfg_lang or "auto"
    if cfg_lang.startswith("zh"):
        return "zh"
    return "auto"


def _strip_sense_tags(raw):
    """SenseVoice prepends <|lang|><|emotion|><|event|><|itn|> meta tags + a BOM."""
    import re
    if not raw:
        return ""
    text = re.sub(r"<\|[^|]+\|>", "", raw).replace("\ufeff", "")
    return text.strip()


def _sense_lang(raw):
    """Recover the detected language tag (e.g. <|yue|>) from SenseVoice output."""
    if not raw:
        return ""
    import re
    m = re.search(r"<\|([a-z]{2,3})\|>", raw)
    tag = (m.group(1) if m else "").lower()
    if tag == "en":
        return "en"
    if tag == "yue":
        return "yue"
    if tag.startswith("zh") or tag == "zh":
        return "zh-CN"
    return ""


def _get_sensevoice():
    global _sensevoice
    if _sensevoice is None:
        from funasr import AutoModel
        _sensevoice = AutoModel(
            model="iic/SenseVoiceSmall", trust_remote_code=True,
            device="cuda", dtype="float16", disable_update=True)
    return _sensevoice


def _transcribe_whisper(path, source=None):
    """Transcribe with faster-whisper. `source` is a size string or CT2 dir."""
    global _LAST_BACKEND, _LAST_PRESET
    cfg = current_settings()
    _, _, device, compute_type = settings_mod.preset_params(cfg)
    if source is None:
        source = "small"
    source = settings_mod.resolve_whisper_source(source)
    model = _load_whisper(source, device, compute_type)
    try:
        segments, info = model.transcribe(path, vad_filter=True)
    except IndexError:
        # Some Cantonese fine-tunes carry no standard language tokens, so
        # auto-detection returns an empty list; force zh to keep dictation up.
        log("whisper language auto-detect failed, retrying with zh")
        segments, info = model.transcribe(path, vad_filter=True, language="zh")
    text = "".join(seg.text for seg in segments).strip()
    _LAST_BACKEND = "whisper"
    _LAST_PRESET = _whisper_label(source)
    return text, info.language


def _transcribe_funasr(path, cfg):
    global _LAST_BACKEND, _LAST_PRESET
    model = _get_sensevoice()
    lang = _map_sense_lang(cfg["language"])
    res = model.generate(input=path, language=lang, use_itn=True)
    raw = res[0]["text"] if res and res[0].get("text") else ""
    text = _strip_sense_tags(raw)
    detected = _sense_lang(raw)
    if not detected:
        requested = cfg["language"]
        detected = requested if requested != "auto" else ""
    _LAST_BACKEND = "sensevoice"
    _LAST_PRESET = "SenseVoice"
    return text, detected


def transcribe_wav(path):
    """Transcribe one wav through the currently configured preset."""
    cfg = current_settings()
    engine, source, device, compute_type = settings_mod.preset_params(cfg)
    if engine == "funasr":
        try:
            return _transcribe_funasr(path, cfg)
        except Exception as e:
            log("funasr failed, falling back to faster-whisper small: " + repr(e))
        return _transcribe_whisper(path, "small")
    if engine == "auto":
        # SenseVoice is fast + good for Cantonese; route English to Whisper.
        try:
            text, lang = _transcribe_funasr(path, cfg)
            if lang.startswith("en") and text:
                log("auto: en detected, routing to faster-whisper small")
                return _transcribe_whisper(path, "small")
            return text, lang
        except Exception as e:
            log("auto funasr failed: " + repr(e))
        return _transcribe_whisper(path, "small")
    return _transcribe_whisper(path, source)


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

    def mk(vk, up=False):
        i = INPUT()
        i.type = INPUT_KEYBOARD
        i.u.ki.wVk = vk
        i.u.ki.wScan = 0
        i.u.ki.dwFlags = KEYEVENTF_KEYUP if up else 0
        i.u.ki.dwExtraInfo = 0x57544144  # 'WTAD'
        return i

    USER32.SendInput.restype = wt.DWORD
    USER32.SendInput.argtypes = [wt.DWORD, ctypes.POINTER(INPUT), ctypes.c_int]
    arr = (INPUT * 4)(mk(VK_CONTROL), mk(VK_V), mk(VK_V, True), mk(VK_CONTROL, True))
    r = USER32.SendInput(4, arr, ctypes.sizeof(INPUT))
    log("paste SendInput -> " + str(r) + "/4")


# ---------------- AppState ----------------
class AppState:
    def __init__(self):
        self.recording = False
        self.recorder = None
        self.converter = None
        self.busy = False


STATE = AppState()

_balloon_available = False
_tray_icon = None
_hook_cb_ref = None
_gesture = None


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


# ---------------- Floating bubble UI ----------------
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
    PAD_X = 16
    PAD_Y = 8
    R = 22                          # corner radius
    SHADOW = 9                      # px of soft drop shadow around the body
    BODY = 48                       # icon-box side length
    ICON = 26                       # icon draw size (px)
    ICON_GAP = 9                    # gap between icon and label text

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

    def __init__(self, font_size=13):
        self.font_size = font_size
        self._hwnd = None
        self._shown = False
        self._hide_timer = None
        self._anim_thread = None
        self._anim_stop = threading.Event()
        self._anim_lock = threading.Lock()
        self._phase = 0.0
        self._mode = "text"
        self._text = ""
        self._cnv_w = 0
        self._cnv_h = 0
        self._x = 0
        self._y = 0
        self._cache = {}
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
    def _static(self, mode):
        """Build the body + shadow + icon once per mode; cached."""
        key = (mode, self._cnv_w, self._cnv_h)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        cnv_w, cnv_h = self._cnv_w, self._cnv_h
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

    def _render(self, mode, text, phase, shake):
        import math
        cnv_w, cnv_h = self._cnv_w, self._cnv_h
        cxc, cyc = cnv_w / 2.0, cnv_h / 2.0
        R = self.R
        hw = (cnv_w - self.SHADOW * 2) / 2.0
        hh = (cnv_h - self.SHADOW * 2) / 2.0

        buf = bytearray(self._static(mode))   # fast copy of cached static layer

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
            ring_off = 2.0 + 6.0 * pulse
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

    # ---- window paint (draw buf into layered window, optional text) ----
    def _paint(self):
        import struct
        try:
            buf, cnv_w, cnv_h = self._render(
                self._mode, self._text, self._phase, self._shake)
            hdc = USER32.GetDC(self._hwnd)
            mem = GDI32.CreateCompatibleDC(hdc)
            bi = struct.pack("<IiiHHIIiiII", 40, cnv_w, -cnv_h, 1, 32, 0, 0, 0, 0, 0, 0)
            bits = ctypes.c_void_p()
            hbmp = GDI32.CreateDIBSection(hdc, bi, 0, ctypes.byref(bits), None, 0)
            old = GDI32.SelectObject(mem, hbmp)
            try:
                ctypes.memmove(bits, bytes(buf), len(buf))
                if self._mode in ("done", "text"):
                    hfont = self._make_font(mem)
                    oldf = GDI32.SelectObject(mem, hfont)
                    GDI32.SetBkMode(mem, 1)
                    col = self.GREEN if self._mode == "done" else self.FG
                    GDI32.SetTextColor(mem, col[0] | (col[1] << 8) | (col[2] << 16))
                    tr = wt.RECT(self._text_x if self._mode == "done" else self.SHADOW,
                                 self.SHADOW + 4, cnv_w - self.SHADOW, cnv_h - self.SHADOW)
                    USER32.DrawTextW(mem, self._text, -1, ctypes.byref(tr),
                                     0x40 | 0x04 | 0x00000001)  # VCENTER|CENTER|SINGLELINE
                    GDI32.SelectObject(mem, oldf)
                    GDI32.DeleteObject(hfont)

                bf = struct.pack("<BBBB", 0, 0, 255, 1)  # premultiplied
                pt_src = wt.POINT(0, 0)
                sz = wt.SIZE(cnv_w, cnv_h)
                pt_dst = wt.POINT(self._x, self._y)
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

    # ---- public state API ----
    def set_mode(self, mode, text="", hold_s=0):
        self._anim_stop.set()
        if self._hide_timer:
            self._hide_timer.cancel(); self._hide_timer = None
        with self._anim_lock:
            self._mode = mode
            self._text = text
            self._phase = 0.0
            self._shake = 2.0 if mode == "error" else 0.0
        self._cnv_w, self._cnv_h = self._canvas_size(mode, text)
        # layout the window
        x, y = _bubble_position(self._cnv_w, self._cnv_h)
        self._x, self._y = x, y
        if mode == "done":
            self._text_x = self.SHADOW + self.PAD_X + self.ICON + self.ICON_GAP
        else:
            self._text_x = 0
        self._paint()
        USER32.SetWindowPos(self._hwnd, HWND_TOPMOST,
                            x, y, self._cnv_w, self._cnv_h,
                            0x0002 | 0x0010)  # NOACTIVATE|SHOWWINDOW
        USER32.ShowWindow(self._hwnd, 4)  # SW_SHOWNOACTIVATE
        self._shown = True

        anim = mode in ("recording", "processing", "error", "locked")
        if anim:
            self._anim_stop.clear()
            self._anim_thread = threading.Thread(target=self._anim_loop, daemon=True)
            self._anim_thread.start()
        elif self._anim_thread is not None:
            self._anim_thread = None

        if hold_s and hold_s > 0:
            self._hide_timer = threading.Timer(hold_s, self.hide)
            self._hide_timer.daemon = True
            self._hide_timer.start()

    def _anim_loop(self):
        import time as _t
        while not self._anim_stop.is_set():
            _t.sleep(1.0 / 30.0)
            with self._anim_lock:
                if self._mode in ("recording", "processing", "locked"):
                    self._phase += 1.0 / 30.0
                else:  # error -> dampen shake
                    self._shake = max(0.0, self._shake - 2.0 / 30.0)
            self._paint()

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


_bubble = None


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
            _tray_icon.BalloonTipText = "Recording" if STATE.recording else "Idle"
            _tray_icon.ShowBalloonTip(500)
    except Exception:
        pass


# ---------------- Hotkey handling ----------------
def _run_full_pipeline():
    """Stop recording and run stop -> transcribe -> convert -> paste."""
    if STATE.recorder is None:
        STATE.busy = False
        return
    STATE.recording = False
    STATE.busy = True
    log("REC_STOP, transcribing")
    bubble_mode("processing")
    STATE.recorder.stop()

    def worker():
        try:
            if not STATE.recorder.save_wav(WAV_SCRATCH):
                log("no audio captured")
                bubble_mode("error", hold_s=2.5)
                return
            text, lang = transcribe_wav(WAV_SCRATCH)
            used = _LAST_PRESET or _BACKEND_LABELS.get(_LAST_BACKEND, _LAST_BACKEND or "?")
            log("transcribed backend=" + used + " lang=" + str(lang) + " text=[" + text + "]")
            if not text:
                bubble_mode("error", hold_s=2.5)
                return
            if settings_mod.should_convert(current_settings(), lang or ""):
                text = STATE.converter.convert(text)
                log("converted=[" + text + "]")
            clipboard_set_text(text)
            send_paste()
            log("pasted")
            bubble_mode("done", text="已貼入 · " + used, hold_s=1.8)
        except Exception as e:
            log("ERROR: " + repr(e))
            bubble_mode("error", hold_s=3)
        finally:
            STATE.busy = False

    threading.Thread(target=worker, daemon=True).start()


def _start_recording():
    device, sample_rate = settings_mod.recording_params(current_settings())
    STATE.recorder = Recorder(sample_rate=sample_rate, device=device)
    try:
        STATE.recorder.start()
    except Exception as e:
        STATE.recorder = None
        log("RECORD START FAILED: " + repr(e))
        bubble_mode("error", hold_s=2.5)
        return False
    STATE.recording = True
    log("REC_START")
    return True


def _discard_recording():
    """Stop and drop any recorder without transcribing (a stray tap)."""
    STATE.recording = False
    if STATE.recorder is not None:
        try:
            STATE.recorder.stop()
        except Exception:
            pass
        STATE.recorder = None
    bubble_hide()


def _enter_locked():
    """Double-tap: drop the trial tap's audio and run a fresh locked stream."""
    _discard_recording()
    if not _start_recording():
        return
    bubble_mode("locked")


def _gesture_on_press():
    """Press goes down: capture starts immediately (bubble appears only once
    the press passes the tap threshold)."""
    _start_recording()


def _gesture_on_hold_press():
    if STATE.recording:
        bubble_mode("recording")


def _gesture_on_tap_alone():
    _discard_recording()


def _gesture_on_double_tap():
    _enter_locked()


def hook_proc(nCode, wParam, lParam):
    if nCode >= 0:
        kbd = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        vk = kbd.vkCode
        msg = wParam
        down = msg in (WM_KEYDOWN, WM_SYSKEYDOWN)
        up = msg in (WM_KEYUP, WM_SYSKEYUP)

        if vk in (VK_CONTROL, VK_LCONTROL, VK_RCONTROL):
            _hotkey_state["ctrl"] = bool(down)
        elif vk in (VK_LWIN, VK_RWIN):
            _hotkey_state["win"] = bool(down)
        elif vk in (VK_MENU, VK_LMENU, VK_RMENU):
            _hotkey_state["alt"] = bool(down)
        elif vk == VK_SHIFT:
            _hotkey_state["shift"] = bool(down)

        hk = current_settings()["hotkey"]
        if down and _gesture is not None:
            if settings_mod.hotkey_match(hk, _hotkey_state, vk):
                if STATE.busy:
                    notify("Still processing, please wait...")
                    return 1  # swallow so it doesn't open Start menu
                _gesture.press_down()
                return 1  # swallow so it doesn't open Start menu
        elif up and _gesture is not None and vk == hk["vk"]:
            _gesture.press_up()

    return USER32.CallNextHookEx(None, nCode, wParam, lParam)


# ---------------- Main ----------------
def open_settings_gui():
    """Launch the PySide6 settings window as a subprocess (avoids importing it)."""
    try:
        import subprocess
        python_exe = os.path.basename(sys.executable)
        subprocess.Popen(
            [sys.executable, os.path.join(MODULE_DIR, "settings_gui.py"), SETTINGS_PATH],
            creationflags=0x08000000 if os.name == "nt" else 0)
    except Exception as e:
        log("open settings gui failed: " + repr(e))


def _start_tray():
    """Optional pystray tray icon with a 'Settings' action; no-op without pystray."""
    global _tray_icon
    try:
        import pystray
        from PIL import Image, ImageDraw
    except Exception:
        return
    try:
        img = Image.new("RGB", (64, 64), (34, 210, 255))
        d = ImageDraw.Draw(img)
        d.ellipse((16, 16, 48, 48), fill=(255, 255, 255))
        menu = pystray.Menu(pystray.MenuItem("Settings", lambda: open_settings_gui()))
        icon = pystray.Icon("WhisperTrad", img, "WhisperTrad · " + _backend_detail(), menu)
        threading.Thread(target=icon.run, daemon=True).start()
        _tray_icon = icon
    except Exception as e:
        log("tray init failed: " + repr(e))


def _warmup_models():
    """Preload the active preset's model(s) in the background so the first
    dictation doesn't pay the full cold-load cost."""
    try:
        cfg = current_settings()
        engine, source, device, compute_type = settings_mod.preset_params(cfg)
        if engine == "funasr":
            log("warmup: loading SenseVoice ...")
            _get_sensevoice()
            log("warmup: SenseVoice ready")
        elif engine == "auto":
            log("warmup: loading SenseVoice + faster-whisper small ...")
            _get_sensevoice()
            _load_whisper("small", device, compute_type)
            log("warmup: SenseVoice + faster-whisper ready")
        else:
            label = settings_mod.preset_label(cfg["model"]["preset"])
            log("warmup: loading %s ..." % label)
            _load_whisper(source, device, compute_type)
            log("warmup: %s ready" % label)
    except Exception as e:
        log("warmup failed: " + repr(e))


def main():
    global _balloon_available, _tray_icon

    cfg = current_settings()
    converter_cfg = cfg["converter"]
    STATE.converter = TradConverter(converter_cfg["python_exe"], converter_cfg["script"])
    try:
        STATE.converter.start()
    except Exception as e:
        print("converter failed:", e)

    threading.Thread(target=_warmup_models, daemon=True).start()
    _start_tray()

    global _gesture
    _gesture = GestureDetector(
        schedule=_timer_schedule,
        cancel=_timer_cancel,
        now=time.monotonic,
        on_press=_gesture_on_press,
        on_hold=_gesture_on_hold_press,
        on_release_stop=_run_full_pipeline,
        on_tap_alone=_gesture_on_tap_alone,
        on_double_tap=_gesture_on_double_tap,
        on_locked_stop=_run_full_pipeline,
    )

    # floating status bubble (Wispr Flow style)
    try:
        global _bubble
        _bubble = Bubble(font_size=13)
        notify("WhisperTrad ready · " + _backend_detail(), accent=True, hold_s=4)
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
    print("Model:", _backend_detail())
    print("Hook:", hex(hook))

    msg = wt.MSG()
    while USER32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        USER32.TranslateMessage(ctypes.byref(msg))
        USER32.DispatchMessageW(ctypes.byref(msg))

    USER32.UnhookWindowsHookEx(hook)


if __name__ == "__main__":
    main()


