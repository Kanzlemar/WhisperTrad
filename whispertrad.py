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
APP_USER_MODEL_ID = "WhisperTrad.App"

# ---------------- Win32 constants ----------------
WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012

USER32 = ctypes.WinDLL("user32", use_last_error=True)
KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)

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


USER32.SetWindowsHookExW.restype = ctypes.c_void_p
USER32.SetWindowsHookExW.argtypes = [ctypes.c_int, LowLevelKeyboardProc,
                                     ctypes.c_void_p, wt.DWORD]
USER32.CallNextHookEx.restype = ctypes.c_ssize_t
USER32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                  ctypes.c_size_t, ctypes.c_size_t]
USER32.UnhookWindowsHookEx.restype = wt.BOOL
USER32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]

USER32.SetProcessDpiAwarenessContext.restype = ctypes.c_long
USER32.SetProcessDpiAwarenessContext.argtypes = [wt.HANDLE]

USER32.GetMessageW.restype = wt.BOOL
USER32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
USER32.TranslateMessage.restype = wt.BOOL
USER32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
USER32.DispatchMessageW.restype = ctypes.c_ssize_t
USER32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]

USER32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
USER32.PostThreadMessageW.restype = wt.BOOL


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


LOG_MAX_BYTES = 2 * 1024 * 1024


def log(msg):
    """Append one timestamped line to app.log.

    Milliseconds matter here: the whole point of the dictation-latency work is
    a press that can take seconds, and a second-resolution stamp cannot tell a
    300 ms open from a 10 s one.
    """
    try:
        now = time.time()
        stamp = time.strftime("%H:%M:%S", time.localtime(now))
        with open(paths.log_path(), "a", encoding="utf-8") as f:
            f.write("%s.%03d %s\n" % (stamp, int(now * 1000) % 1000, msg))
    except Exception:
        pass


def rotate_log(path, max_bytes=LOG_MAX_BYTES):
    """Move an oversized log aside as ``<path>.1``; keep exactly one previous.

    app.log is append-only across app versions, so without this a latency
    report is buried among several builds' worth of lines. Returns True when a
    rotation actually happened.
    """
    try:
        if max_bytes <= 0 or os.path.getsize(path) < max_bytes:
            return False
    except OSError:
        return False
    try:
        os.replace(path, path + ".1")  # replaces any older previous file
        return True
    except OSError:
        return False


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
import model_resolution
import paths
import settings as settings_mod
from session import Session
from transcriber import Transcriber

# ---------------- AppState -> session state ----------------
_controller = None  # the DictationController, wired once in main()
_cfg_store = None   # the ConfigStore (settings snapshot), wired once in main()

_balloon_available = False
_tray_icon = None
_tray_icons = {}
_tray_state = None
_main_thread_id = None
_hook_cb_ref = None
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


# ---------------- Simplified -> Traditional ----------------
# In-process via the converter module (OpenCC s2hk + POST_FIX). No subprocess,
# no python.exe �X works identically under PyInstaller.



# ---------------- Floating bubble UI -----------------------------
# Deep module bubble.py encapsulates the Win32 Layered Window and GDI
# rasterizer. Re-exported here so callers and tests can access it directly.
import bubble as _bubble_mod
from bubble import Bubble

_bubble_position = _bubble_mod.bubble_position


# Bubble class and rasterizer extracted into bubble.py


_TRAY_ACTIVE_MODES = ("recording", "processing", "locked", "error")


def _resting_tray_state():
    if _controller is not None and _controller.paused:
        return "paused"
    return "idle"


def _update_tray_icon(state):
    """Switch the live tray icon image to reflect app state (best-effort)."""
    global _tray_state
    if _tray_icon is None or state == _tray_state:
        return
    img = _tray_icons.get(state)
    if img is None:
        return
    try:
        _tray_icon.icon = img
        _tray_state = state
    except Exception:
        pass


def bubble_mode(mode, text="", hold_s=0):
    if _bubble is not None:
        _bubble.set_mode(mode, text=text, hold_s=hold_s)
    if mode in _TRAY_ACTIVE_MODES:
        _update_tray_icon(mode)
    else:
        _update_tray_icon(_resting_tray_state())


def bubble_hide():
    if _bubble is not None:
        _bubble.hide()
    _update_tray_icon(_resting_tray_state())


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


_ui_queue = queue.Queue()
_ui_worker_thread = None
_ui_worker_lock = threading.Lock()


def _run_ui_queue():
    while True:
        fn, args, kwargs = _ui_queue.get()
        try:
            fn(*args, **kwargs)
        except Exception as e:
            log("ui dispatch error: " + repr(e))
        finally:
            _ui_queue.task_done()


def _ensure_ui_worker():
    global _ui_worker_thread
    t = _ui_worker_thread
    if t is not None and t.is_alive():
        return
    with _ui_worker_lock:
        if _ui_worker_thread is None or not _ui_worker_thread.is_alive():
            _ui_worker_thread = threading.Thread(
                target=_run_ui_queue, daemon=True, name="whispertrad-ui")
            _ui_worker_thread.start()


def _post_ui(fn, *args, **kwargs):
    """Run a bubble/notify update on the single FIFO UI worker thread."""
    _ensure_ui_worker()
    _ui_queue.put((fn, args, kwargs))


def bubble_mode_async(mode, text="", hold_s=0):
    """Non-blocking FIFO wrapper over ``bubble_mode`` for hook-thread callers."""
    _post_ui(bubble_mode, mode, text=text, hold_s=hold_s)


def bubble_hide_async():
    """Non-blocking FIFO wrapper over ``bubble_hide`` for hook-thread callers."""
    _post_ui(bubble_hide)


def bubble_preview(text):
    if _bubble is not None:
        _bubble.set_preview(text)


def bubble_preview_async(text):
    """Non-blocking FIFO wrapper over ``bubble_preview`` for live drafts."""
    _post_ui(bubble_preview, text)


def notify_async(msg, accent=False, hold_s=2.5):
    """Non-blocking FIFO wrapper over ``notify`` for hook-thread callers."""
    _post_ui(notify, msg, accent=accent, hold_s=hold_s)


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


def handle_event(kind, vk, hook_in_t=None):
    """Delegate one key event to the dictation controller.

    ``_controller`` is wired in ``main()``; before that (or without a hook) the
    event is ignored. Returns True when the key must be swallowed.
    """
    if _controller is not None:
        return _controller.handle_event(kind, vk, hook_in_t=hook_in_t)
    return False


HOOK_SLOW_S = 2.0


def hook_watch(elapsed_s):
    """Warn when one hook callback ran long enough for Windows to drop it.

    A blocking low-level keyboard hook is bypassed after Windows' patience
    runs out and can be silently unhooked, which kills the hotkey until the
    app restarts. The warning itself must never run inline, so it goes to a
    thread. Returns True when it fired.
    """
    if elapsed_s <= HOOK_SLOW_S:
        return False

    def warn():
        msg = "hook blocked %.1fs - Windows may drop the hotkey" % elapsed_s
        log(msg)
        notify(msg, hold_s=5)

    threading.Thread(target=warn, daemon=True, name="hook-watch").start()
    return True


def hook_proc(nCode, wParam, lParam):
    """Thin Win32 adapter: decode the event, then delegate to handle_event."""
    t_in = time.perf_counter()
    if nCode >= 0:
        kbd = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
        vk = kbd.vkCode
        if wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
            kind = "down"
        elif wParam in (WM_KEYUP, WM_SYSKEYUP):
            kind = "up"
        else:
            kind = None
        if kind is not None:
            swallow = handle_event(kind, vk, t_in)
            hook_watch(time.perf_counter() - t_in)
            if swallow:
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


def open_onboarding_gui():
    """Open the first-run onboarding wizard on the shared settings GUI thread.

    Shares ``_settings_win`` with ``open_settings_gui`` so the wizard and the
    settings window can never be open at the same time.
    """
    global _settings_win
    with _settings_win_lock:
        if _settings_win is not None:
            return  # a settings window or onboarding wizard is already open
        _settings_win = threading.Event()
    try:
        _ensure_settings_gui()
        _settings_gui_reqs.put((
            "onboarding",
            (paths.settings_file(), _trigger_warmup_async),
            _settings_closed,
        ))
    except Exception as e:
        with _settings_win_lock:
            _settings_win = None
        log("open onboarding gui failed: " + repr(e))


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


def diagnose_mic():
    """Tray action: time one open per host API entry for the configured mic.

    Runs off the tray thread because it opens real device streams, and it is a
    one-shot action rather than part of dictation: the answer goes to the log
    in full detail and to the bubble as one comparison line.
    """
    def worker():
        try:
            rec = current_settings().get("recording", {})
            enum_ms, rows = audio_io.diagnose_open_times(
                rec.get("device", "default"), rec.get("sample_rate", 16000))
            for row in rows:
                log("MIC DIAG %-16s index=%d rate=%d open=%.0fms start=%.0fms%s"
                    % (row["hostapi"], row["index"], row["rate"],
                       row["ms"] or 0.0, row.get("start_ms") or 0.0,
                       "" if row["error"] is None
                       else " error=" + row["error"]))
            notify(audio_io.format_diagnosis(enum_ms, rows), hold_s=8)
        except Exception as e:
            log("mic diagnosis failed: " + repr(e))
            notify("咪高峰診斷失敗", hold_s=4)

    threading.Thread(target=worker, daemon=True, name="mic-diagnosis").start()


def _patch_pystray_message_filter(win32_mod=None):
    """Make pystray tolerate WinError 5 from ChangeWindowMessageFilterEx.

    pystray calls this in _create_window() to receive WM_TASKBARCREATED when
    elevated. Across a Windows UIPI/permission boundary (e.g. launched from
    rustyfiles.exe or a restricted shell) the call raises PermissionError
    (WinError 5), killing the tray thread. Swallow only that exact error and
    return Win32 TRUE (1); every other error still propagates.
    """
    if win32_mod is None:
        try:
            import pystray._util.win32 as win32_mod
        except Exception:
            return False
    orig = getattr(win32_mod, "ChangeWindowMessageFilterEx", None)
    if orig is None or getattr(orig, "_whispertrad_safe", False):
        return False
    logged = [False]

    def safe_change_window_message_filter_ex(
            hwnd, message, action, change_filter):
        try:
            return orig(hwnd, message, action, change_filter)
        except OSError as e:
            if getattr(e, "winerror", None) != 5:
                raise
            if not logged[0]:
                logged[0] = True
                log("tray: ChangeWindowMessageFilterEx denied (WinError 5); "
                    "continuing without WM_TASKBARCREATED filter")
            return 1

    safe_change_window_message_filter_ex._whispertrad_safe = True
    win32_mod.ChangeWindowMessageFilterEx = \
        safe_change_window_message_filter_ex
    return True


def _start_tray():
    """Optional pystray tray icon: 設定 / 暫停錄音 / 咪高峰診斷 / Debug Log / 退出.

    Without pystray/PIL (wrong interpreter — e.g. Python 3.14 next to the
    bat-pinned 3.10) the icon cannot exist and Settings would be unreachable,
    so the missing-dependency case is logged loudly instead of silently
    returning.
    """
    global _tray_icon, _tray_icons, _tray_state
    try:
        import pystray
        from PIL import Image, ImageDraw  # noqa: F401
    except Exception as e:
        log("tray init failed: pystray/PIL unavailable %r "
            "-- no tray icon, Settings unreachable" % (e,))
        return
    _patch_pystray_message_filter()
    try:
        import app_icon
        light_bar = app_icon.is_light_taskbar()
        _tray_icons = {
            st: app_icon.render_tray_icon(
                st, size=64, light_taskbar=light_bar)
            for st in ("idle", "recording", "processing",
                       "locked", "error", "paused")
        }
        initial_state = _resting_tray_state()
        _tray_state = initial_state

        def _toggle_pause(icon, item):
            if _controller is not None:
                _controller.toggle_pause()
            _update_tray_icon(_resting_tray_state())
            icon.update_menu()

        menu = pystray.Menu(
            pystray.MenuItem("設定", lambda: open_settings_gui()),
            pystray.MenuItem(
                lambda item: "恢復錄音" if _controller is not None and _controller.paused else "暫停錄音",
                _toggle_pause,
                checked=lambda item: _controller is not None and _controller.paused,
            ),
            pystray.MenuItem("開啟 Debug Log", lambda: open_log_viewer()),
            pystray.MenuItem("咪高峰診斷", lambda: diagnose_mic()),
            pystray.MenuItem("退出", lambda: quit_app()),
        )
        icon = pystray.Icon("WhisperTrad", _tray_icons[initial_state],
                            "WhisperTrad · "
                            + model_resolution.backend_label(current_settings()), menu)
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
    label = model_resolution.backend_label(cfg)
    log("Preloading model: %s ..." % label)
    t0 = time.time()
    try:
        _transcriber.warmup(cfg)
        elapsed = time.time() - t0
        log("Model ready in %.1fs — first dictation will be fast."
            % elapsed)
        notify("模型就緒 · %s · %.1f秒" % (label, elapsed), hold_s=4)
    except Exception as e:
        if not model_resolution.has_local_model(cfg):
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


def _trigger_warmup_async():
    """Preload the model on a daemon thread so the UI thread never blocks."""
    threading.Thread(target=_warmup_models, name="model-warmup",
                     daemon=True).start()


def _maybe_open_onboarding(cfg=None, launcher=None):
    """Launch the first-run wizard off the main thread when setup is pending."""
    if cfg is None:
        cfg = current_settings()
    if settings_mod.onboarding_completed(cfg):
        return False
    if launcher is None:
        launcher = open_onboarding_gui
    threading.Thread(target=launcher, name="onboarding-open",
                     daemon=True).start()
    return True


def _set_dpi_aware():
    """Declare per-monitor V2 DPI awareness up front."""
    _bubble_mod.set_dpi_aware()


def _set_app_user_model_id():
    """Bind the process to WhisperTrad's AppUserModelID for taskbar icons."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            APP_USER_MODEL_ID)
    except Exception:
        pass


def _process_integrity_rid():
    """Return this process's integrity RID (e.g. 0x1000/0x2000/0x3000).

    Returns None on non-Windows or on any error. Explicit argtypes/restype are
    set so 64-bit pointers never raise OverflowError.
    """
    if sys.platform != "win32":
        return None
    try:
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        kernel32.GetCurrentProcess.restype = wt.HANDLE
        kernel32.GetCurrentProcess.argtypes = []
        kernel32.CloseHandle.restype = wt.BOOL
        kernel32.CloseHandle.argtypes = [wt.HANDLE]

        advapi32.OpenProcessToken.restype = wt.BOOL
        advapi32.OpenProcessToken.argtypes = [
            wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
        advapi32.GetTokenInformation.restype = wt.BOOL
        advapi32.GetTokenInformation.argtypes = [
            wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD,
            ctypes.POINTER(wt.DWORD)]
        advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(
            ctypes.c_ubyte)
        advapi32.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
        advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wt.DWORD)
        advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wt.DWORD]

        TOKEN_QUERY = 0x0008
        TokenIntegrityLevel = 25
        token = wt.HANDLE()
        if not advapi32.OpenProcessToken(
                kernel32.GetCurrentProcess(), TOKEN_QUERY,
                ctypes.byref(token)):
            return None
        try:
            needed = wt.DWORD(0)
            advapi32.GetTokenInformation(
                token, TokenIntegrityLevel, None, 0, ctypes.byref(needed))
            if not needed.value:
                return None
            buf = ctypes.create_string_buffer(needed.value)
            if not advapi32.GetTokenInformation(
                    token, TokenIntegrityLevel, buf, needed,
                    ctypes.byref(needed)):
                return None
            # TOKEN_MANDATORY_LABEL starts with SID_AND_ATTRIBUTES: {PSID; DWORD}
            sid = ctypes.c_void_p.from_buffer(buf).value
            if not sid:
                return None
            count_ptr = advapi32.GetSidSubAuthorityCount(sid)
            if not count_ptr:
                return None
            count = count_ptr.contents.value
            if not count:
                return None
            rid_ptr = advapi32.GetSidSubAuthority(sid, count - 1)
            if not rid_ptr:
                return None
            return int(rid_ptr.contents.value)
        finally:
            kernel32.CloseHandle(token)
    except Exception:
        return None


def _warn_if_low_integrity(rid=None):
    """Log loudly when this process is below Medium integrity (UIPI)."""
    rid = _process_integrity_rid() if rid is None else rid
    if rid is not None and rid < 0x2000:
        log("WARNING: running at low integrity level (0x%x) — Windows UIPI "
            "will block tray icon and Ctrl+Win hotkey; move dist\\WhisperTrad "
            "outside the sandboxed repo or run icacls /setintegritylevel Medium"
            % rid)
        return True
    return False


def main():
    global _balloon_available, _tray_icon
    global _transcriber, _session, _bubble, _main_thread_id
    global _controller, _cfg_store

    _main_thread_id = KERNEL32.GetCurrentThreadId()

    # Rotate before anything writes: a log spanning several app versions makes
    # a latency report unreadable, and the diagnostic work depends on the log.
    rotate_log(paths.log_path())

    # No console in a windowed build: send everything to app.log instead.
    out, err = redirect_stdio(paths.log_path())
    sys.stdout, sys.stderr = out, err
    install_excepthooks(log)

    _set_dpi_aware()
    _set_app_user_model_id()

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
    _warn_if_low_integrity()

    _transcriber = Transcriber(model_resolution, log=log)

    # Tray before model load, load off the main thread: a 40s CUDA preload
    # used to sit between the double-click and anything visible (no tray, no
    # hotkey), so the app looked dead and relaunching killed the in-flight
    # load. The pool lock in Transcriber makes a dictation racing the warmup
    # share the single load instead of starting a second one.
    _start_tray()
    _trigger_warmup_async()

    recorder = audio_io.Recorder(log=log)
    _session = Session(
        recorder=recorder,
        transcriber=_transcriber,
        converter=converter,
        deliver=delivery.Delivery(log=log).deliver,
        settings_getter=current_settings,
        recording_params=settings_mod.recording_params,
        delivery_mode=settings_mod.delivery_mode,
        log=log,
        bubble=bubble_mode_async,
        hide_bubble=bubble_hide_async,
        preview=bubble_preview_async,
        wav_scratch=paths.wav_scratch(),
    )

    _controller = _controller_mod.DictationController(
        session=_session,
        settings_getter=current_settings,
        notify=notify_async,
        bubble=bubble_mode_async,
        log=log,
    )

    # floating status bubble (Wispr Flow style). The opening status is a
    # loading state — the model is still preloading off-thread; the truthful
    # "模型就緒" notice comes from _warmup_models when the load lands.
    try:
        _bubble = Bubble(font_size=11)
        if hasattr(_bubble, "set_level_getter"):
            _bubble.set_level_getter(lambda: recorder.level)
        notify("載入模型中… · " + model_resolution.backend_label(current_settings()),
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
    log("Model: " + model_resolution.backend_label(current_settings()))
    log("Hook: " + hex(hook))

    # First-run wizard: opened off the main thread so booting the Qt GUI (up
    # to 20s) never delays the message pump or the WH_KEYBOARD_LL hotkey.
    _maybe_open_onboarding()

    msg = wt.MSG()
    while USER32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        USER32.TranslateMessage(ctypes.byref(msg))
        USER32.DispatchMessageW(ctypes.byref(msg))

    USER32.UnhookWindowsHookEx(hook)


if __name__ == "__main__":
    main()
