# controller.py - the dictation control loop behind one small interface.
#
# One seam ahead of the Win32 hook: feed ``handle_event(kind, vk)``, get a
# swallow/ignore decision and the side effects (session start/stop/discard,
# locked mode, bubble framing, busy notification). The controller owns the
# hotkey modifier state between events, the paused guard, and the gesture
# state machine (tap vs hold timing, double-tap window, locked stream) that
# used to be split across hotkey_decision, gestures, and whispertrad.py.
#
# Session, settings-getter, notify, and bubble arrive as injected adapters.
# Timer scheduling (schedule, cancel, now) is injectable so the control loop
# and gesture timings are fully unit-testable with deterministic clocks.
import threading
import time

import hotkey_chord
import timing

HOLD_THRESHOLD_S = 0.3          # a press held >= this is a hold-to-talk
DOUBLE_CLICK_WINDOW_S = 0.45    # two taps closer than this are a double-tap
BUSY_NOTIFY = "Still processing, please wait..."
WARMING_UP_NOTIFY = "模型仲載入緊，請等一等…"
OPENING_NOTIFY = "咪高峰仲開緊，請等一等"


def _default_schedule(delay, fn):
    t = threading.Timer(delay, fn)
    t.daemon = True
    t.start()
    return t


def _default_cancel(handle):
    if handle is not None:
        try:
            handle.cancel()
        except Exception:
            pass


class DictationController:
    """The app's control loop: key events in, session and bubble effects out.

    Owns modifier state, chord matching, busy/paused rules, and gesture timing
    (tap, hold, double-tap, locked mode).
    """

    def __init__(self, session, settings_getter,
                 notify=None, bubble=None, log=None,
                 schedule=None, cancel=None, now=None,
                 hold_threshold_s=HOLD_THRESHOLD_S,
                 double_click_window_s=DOUBLE_CLICK_WINDOW_S,
                 gesture=None):
        self._session = session
        self._get_settings = settings_getter
        self._notify = notify or (lambda msg, **kw: None)
        self._bubble = bubble or (lambda mode, **kw: None)
        self._log = log or (lambda msg: None)

        self._schedule = schedule or _default_schedule
        self._cancel = cancel or _default_cancel
        self._now = now or time.monotonic
        self._hold_s = hold_threshold_s
        self._window_s = double_click_window_s

        self._hotkey_state = dict.fromkeys(hotkey_chord.FLAG_NAMES, False)
        self._paused = False

        # Gesture state machine: IDLE | PRESSING | WAIT | LOCKED
        self._gesture_state = "IDLE"
        self._key_down = False
        self._down_t = None
        self._hold_timer = None
        self._window_timer = None
        self._hold_passed = False   # the press cleared the 300 ms tap gate
        self._last_vk = None        # the chord key, for the locked-mode record
        self._press = None          # the timing record this gesture owns

    @property
    def paused(self):
        """True while the hotkey is muted (暫停錄音)."""
        return self._paused

    def toggle_pause(self):
        """Flip the pause flag; True after the call means the hotkey is muted."""
        self._paused = not self._paused
        return self._paused

    def handle_event(self, kind, vk, hook_in_t=None):
        """Feed one key event; returns True when the key must be swallowed.

        ``kind`` is "down" or "up"; ``vk`` is the Win32 virtual-key code.
        ``hook_in_t`` is the hook's ``perf_counter()`` at entry, so the latency
        record is anchored at the key event and not at the chord decision.
        """
        self._hotkey_state = hotkey_chord.update_modifiers(
            self._hotkey_state, kind, vk)

        if self._paused:
            return False

        cfg = self._get_settings()
        hk = cfg.get("hotkey", {})

        if kind == "down":
            if not hotkey_chord.match(hk, self._hotkey_state, vk):
                return False

            if self._session is not None and getattr(self._session, "warming_up", False):
                self._notify(WARMING_UP_NOTIFY)
                return True

            if self._session is not None and getattr(self._session, "busy", False):
                self._notify(BUSY_NOTIFY)
                return True

            if not self._key_down:      # a key repeat restarts nothing
                self._press = timing.begin(vk, hook_in_t)
                timing.mark("chord")
            self._last_vk = vk
            self._on_press_down()
            timing.mark("dispatch_done")
            return True

        if kind == "up":
            # press_up asymmetry: base-key release fires even when chord not fully held
            if vk == hk.get("vk"):
                self._on_press_up()
                return False
            return False

        return False

    def enter_locked(self):
        """Double-tap: drop the trial tap's audio and run a fresh locked stream."""
        if self._session is not None:
            self._session.discard()
            # the locked dictation is a dictation: measure it, or the one
            # deliverable stream would be the only unmeasured one
            press = self._press = timing.begin(self._last_vk or 0x5B)
            timing.mark("locked")
            if self._session.start_async(lambda: self._opened(press)):
                self._bubble("locked")
                timing.mark("bubble")

    def _opened(self, press=None):
        """The mic finished opening on the session's worker thread.

        ``press`` is the timing record of the press that opened the mic, so a
        worker landing late cannot close the record of a newer press.

        For a hold the visible outcome is still the 300 ms gate's call, not the
        open's: a press still inside the window must not flash a mic
        (ADR-0007). For a locked dictation ``enter_locked`` already shows the
        violet ``"locked"`` bubble, so the landing keeps it (instead of
        overwriting it with ``"recording"``) and only closes its press record
        (ticket 01: every dictation is measured).
        """
        timing.mark("open_done")
        if self._gesture_state == "LOCKED":
            timing.finish(self._log, press)
            return
        if self._hold_passed and self._gesture_state == "PRESSING":
            self._bubble("recording")
            timing.mark("bubble")
            timing.finish(self._log, press)

    # ---- Internal gesture state transitions ----

    def _on_press_down(self):
        if self._key_down:
            return  # key repeat
        self._key_down = True

        if self._gesture_state == "LOCKED":
            # One press while locked: run full pipeline and return to idle
            self._gesture_state = "IDLE"
            if self._session is not None:
                self._session.stop_and_deliver()
            return

        if self._gesture_state == "WAIT":
            # Second tap inside window: enter LOCKED mode
            self._cancel(self._window_timer)
            self._window_timer = None
            self._gesture_state = "LOCKED"
            self.enter_locked()
            return

        self._gesture_state = "PRESSING"
        self._hold_passed = False
        self._down_t = self._now()
        if self._session is not None:
            press = self._press
            if not self._session.start_async(lambda: self._opened(press)):
                # a previous open is still in flight; say so instead of
                # starting a press that cannot become a recording
                self._notify(OPENING_NOTIFY)
        self._hold_timer = self._schedule(self._hold_s, self._hold_fired)

    def _on_press_up(self):
        if not self._key_down:
            return
        self._key_down = False

        if self._gesture_state == "LOCKED":
            return  # releasing the second tap's key; stay locked

        if self._gesture_state == "PRESSING":
            self._cancel(self._hold_timer)
            self._hold_timer = None
            # A release that lands while the mic is still opening is a stray
            # tap, not a hold: the open's cost must never become a phantom
            # hold with an empty transcript (ADR-0007).
            if self._session is not None and self._session.stop_if_opening():
                self._gesture_state = "IDLE"
                self._hold_passed = False
                return
            elapsed = self._now() - self._down_t
            if elapsed >= self._hold_s:
                # Held long enough: hold-to-talk stop and deliver
                self._gesture_state = "IDLE"
                if self._session is not None:
                    self._session.stop_and_deliver()
            else:
                # Short tap: wait for possible double-tap
                self._gesture_state = "WAIT"
                self._window_timer = self._schedule(
                    self._window_s, self._window_fired)
            return

        # IDLE: leftover up from a locked-stop press, ignored

    def _hold_fired(self):
        if self._gesture_state == "PRESSING" and self._key_down:
            self._hold_timer = None
            self._hold_passed = True
            if self._session is not None and getattr(self._session, "recording", False):
                self._bubble("recording")
                timing.mark("bubble")
                # the press is measured up to its visible outcome
                timing.finish(self._log, self._press)
            elif (self._session is not None
                  and getattr(self._session, "state", "") == "opening"):
                # slow mic: say it is opening instead of showing nothing
                self._bubble("text", text="開啟咪高峰…")
                timing.mark("opening_bubble")

    def _window_fired(self):
        if self._gesture_state == "WAIT":
            self._window_timer = None
            self._gesture_state = "IDLE"
            if self._session is not None:
                self._session.discard()
