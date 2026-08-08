# WhisperTrad hotkey gesture detector.
#
# Pure-Python, Win32-free state machine that turns raw hotkey down/up events
# into gestures: tap, hold (long press), double-tap, and locked-mode stop.
# All timing decisions come from an injected clock, so the tap-vs-hold
# boundary is deterministic and unit-testable without any windowing/audio
# machinery. The app's keyboard hook feeds events in; callbacks drive the
# recorder/bubble/pipeline.
#
# States:
#   IDLE      nothing happening
#   PRESSING  a key is down; still too early to tell tap vs hold
#   WAIT      a quick tap was released; double-click window is open
#   LOCKED    double-tap locked: recording continues until a press stops it
#
# Timeline:
#   down                       -> PRESSING (immediately fires on_press)
#   hold-threshold elapsed
#     while still down         -> fires on_hold (bubble hint; decision is
#                                 already clock-based)
#   up after >= threshold      -> fires on_release_stop (full pipeline)
#   up before threshold        -> WAIT, window armed
#   second down inside window  -> LOCKED, fires on_double_tap
#   window elapses             -> fires on_tap_alone  (does nothing)
#   any press while LOCKED     -> fires on_locked_stop, back to IDLE

import time

HOLD_THRESHOLD_S = 0.3      # a press held >= this is a hold-to-talk
DOUBLE_CLICK_WINDOW_S = 0.45  # two taps closer than this are a double-tap


class GestureDetector:
    def __init__(self, schedule, cancel, now=None,
                 on_press=None, on_hold=None, on_release_stop=None,
                 on_tap_alone=None, on_double_tap=None, on_locked_stop=None,
                 hold_threshold_s=HOLD_THRESHOLD_S,
                 double_click_window_s=DOUBLE_CLICK_WINDOW_S):
        self._schedule = schedule
        self._cancel = cancel
        self._now = now or time.monotonic
        self._on_press = on_press
        self._on_hold = on_hold
        self._on_release_stop = on_release_stop
        self._on_tap_alone = on_tap_alone
        self._on_double_tap = on_double_tap
        self._on_locked_stop = on_locked_stop
        self._hold_s = hold_threshold_s
        self._window_s = double_click_window_s

        self._state = "IDLE"
        self._down = False
        self._down_t = None
        self._hold_timer = None
        self._window_timer = None

    # ---- public events from the hook ----
    def press_down(self):
        if self._down:
            return  # key repeat / already tracked
        self._down = True

        if self._state == "LOCKED":
            # one press while locked: run the full pipeline and return to idle
            self._state = "IDLE"
            self._fire(self._on_locked_stop)
            return

        if self._state == "WAIT":
            # second tap inside the window: LOCKED, keep recording
            self._cancel(self._window_timer)
            self._window_timer = None
            self._state = "LOCKED"
            self._fire(self._on_double_tap)
            return

        self._state = "PRESSING"
        self._down_t = self._now()
        self._fire(self._on_press)
        self._hold_timer = self._schedule(self._hold_s, self._hold_fired)

    def press_up(self):
        if not self._down:
            return
        self._down = False

        if self._state == "LOCKED":
            return  # releasing the second tap's key; stay locked

        if self._state == "PRESSING":
            self._cancel(self._hold_timer)
            self._hold_timer = None
            elapsed = self._now() - self._down_t
            if elapsed >= self._hold_s:
                self._state = "IDLE"
                self._fire(self._on_release_stop)
            else:
                self._state = "WAIT"
                self._window_timer = self._schedule(self._window_s,
                                                    self._window_fired)
            return

        # IDLE: leftover up from a locked-stop press, ignored

    # ---- scheduler callbacks ----
    def _hold_fired(self):
        if self._state == "PRESSING" and self._down:
            self._hold_timer = None
            self._fire(self._on_hold)

    def _window_fired(self):
        if self._state == "WAIT":
            self._window_timer = None
            self._state = "IDLE"
            self._fire(self._on_tap_alone)

    @staticmethod
    def _fire(cb):
        if cb:
            cb()