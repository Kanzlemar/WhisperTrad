# Tests for the WhisperTrad hotkey gesture detector (pure Python, no Win32).
# Ticket 01 (detector) + Ticket 02 (state machine) — same seam.
import unittest

from gestures import (
    DOUBLE_CLICK_WINDOW_S,
    HOLD_THRESHOLD_S,
    GestureDetector,
)


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def advance(self, dt):
        self.t += dt


class FakeScheduler:
    """Timers are recorded and fired manually; delay is only recorded."""

    def __init__(self):
        self._seq = 0
        self.pending = []

    def schedule(self, delay, fn):
        self._seq += 1
        self.pending.append((self._seq, delay, fn))
        return self._seq

    def cancel(self, handle):
        self.pending = [p for p in self.pending if p[0] != handle]

    def fire(self, handle=None):
        if handle is None:
            if self.pending:
                return self._fire(self.pending[0][0])
            return None
        return self._fire(handle)

    def _fire(self, handle):
        for i, p in enumerate(self.pending):
            if p[0] == handle:
                self.pending.pop(i)
                p[2]()
                return handle
        return None


class Recorder:
    def __init__(self):
        self.events = []

    def press(self):
        self.events.append("press")

    def hold(self):
        self.events.append("hold")

    def release_stop(self):
        self.events.append("release_stop")

    def tap_alone(self):
        self.events.append("tap_alone")

    def double_tap(self):
        self.events.append("double_tap")

    def locked_stop(self):
        self.events.append("locked_stop")


def make():
    sched = FakeScheduler()
    clock = FakeClock()
    rec = Recorder()
    d = GestureDetector(
        schedule=sched.schedule,
        cancel=sched.cancel,
        now=clock.now,
        on_press=rec.press,
        on_hold=rec.hold,
        on_release_stop=rec.release_stop,
        on_tap_alone=rec.tap_alone,
        on_double_tap=rec.double_tap,
        on_locked_stop=rec.locked_stop,
    )
    return d, sched, clock, rec


class GestureTapTest(unittest.TestCase):
    def test_quick_tap_alone_fires_nothing_but_cleanup(self):
        """A press released faster than the tap threshold is a tap: no
        hold, no release-stop; when the double-click window elapses without
        a second press it fires 'tap_alone' and returns to idle."""
        d, sched, clock, rec = make()
        d.press_down()
        self.assertEqual(rec.events, ["press"])
        clock.advance(0.2)
        d.press_up()
        self.assertEqual(rec.events, ["press"])
        self.assertEqual(len(sched.pending), 1)  # the double-click window
        sched.fire()
        self.assertEqual(rec.events, ["press", "tap_alone"])
        # back to idle: a new press begins a fresh press
        d.press_down()
        self.assertEqual(rec.events, ["press", "tap_alone", "press"])

    def test_long_press_confirms_hold_and_release_ends(self):
        """After the hold threshold elapses the press is a hold; releasing
        it fires release_stop at the end."""
        d, sched, clock, rec = make()
        d.press_down()
        # hold timer fires while still down
        hold_timer = sched.pending[0][0]
        sched.fire(hold_timer)
        self.assertEqual(rec.events, ["press", "hold"])
        clock.advance(0.5)
        d.press_up()
        self.assertEqual(rec.events, ["press", "hold", "release_stop"])

    def test_tap_release_before_threshold_never_fires_hold(self):
        d, sched, clock, rec = make()
        d.press_down()
        clock.advance(0.2)
        d.press_up()  # well under tap_max
        self.assertNotIn("hold", rec.events)
        self.assertNotIn("release_stop", rec.events)
        # the held-timer must have been cancelled; only the window is pending
        self.assertEqual(len(sched.pending), 1)
        sched.fire()
        self.assertNotIn("hold", rec.events)

    def test_repeat_keydown_is_ignored(self):
        """A held key sends repeated down scan; only the first press fires."""
        d, sched, clock, rec = make()
        d.press_down()
        d.press_down()
        d.press_down()
        self.assertEqual(rec.events, ["press"])

    def test_exact_threshold_boundary_is_a_hold(self):
        """A press held for exactly HOLD_THRESHOLD_S counts as a hold, and
        one a hair under it is a tap — even if the hold timer callback has
        not yet fired (the decision is clock-based, not timer-based)."""
        d, sched, clock, rec = make()
        d.press_down()
        clock.advance(HOLD_THRESHOLD_S)  # exactly 0.3s, no timer fired yet
        d.press_up()
        self.assertNotIn("tap_alone", rec.events)
        self.assertIn("release_stop", rec.events)

    def test_just_under_threshold_is_a_tap(self):
        d, sched, clock, rec = make()
        d.press_down()
        clock.advance(HOLD_THRESHOLD_S - 0.001)
        d.press_up()
        self.assertEqual(rec.events, ["press"])
        sched.fire()
        self.assertIn("tap_alone", rec.events)


class GestureDoubleTapTest(unittest.TestCase):
    def test_second_press_within_window_enters_locked(self):
        d, sched, clock, rec = make()
        d.press_down()
        clock.advance(0.2)
        d.press_up()  # first tap, releases under threshold
        self.assertEqual(len(sched.pending), 1)
        d.press_down()  # second press within the window
        self.assertEqual(rec.events, ["press", "double_tap"])
        self.assertNotIn("tap_alone", rec.events)

    def test_release_after_double_tap_stays_locked(self):
        d, sched, clock, rec = make()
        d.press_down()
        clock.advance(0.2)
        d.press_up()    # first tap
        d.press_down()  # -> locked
        clock.advance(0.2)
        d.press_up()    # releasing the second tap's key must not unlock
        self.assertEqual(rec.events, ["press", "double_tap"])

    def test_locked_press_stops(self):
        """While locked, one press fires locked_stop and returns to idle."""
        d, sched, clock, rec = make()
        d.press_down()
        clock.advance(0.2)
        d.press_up()
        d.press_down()  # double-tap -> locked
        clock.advance(0.2)
        d.press_up()
        d.press_down()  # press while locked -> stop & process
        self.assertEqual(rec.events, ["press", "double_tap", "locked_stop"])
        clock.advance(0.2)
        d.press_up()
        # now idle again: a fresh press resumes normal gestures
        d.press_down()
        clock.advance(0.2)
        d.press_up()
        sched.fire()  # double-click window elapses -> tap alone
        self.assertEqual(rec.events, ["press", "double_tap", "locked_stop",
                                      "press", "tap_alone"])

    def test_double_tap_window_expiry_then_fresh_press(self):
        d, sched, clock, rec = make()
        d.press_down()
        clock.advance(0.2)
        d.press_up()
        # window elapses: tap alone
        sched.fire()
        self.assertEqual(rec.events, ["press", "tap_alone"])
        d.press_down()
        self.assertEqual(rec.events, ["press", "tap_alone", "press"])

    def test_in_window_second_press_cancels_window(self):
        d, sched, clock, rec = make()
        d.press_down()
        clock.advance(0.2)
        d.press_up()
        d.press_down()  # consumes the window
        # the cancelled window must not fire tap_alone even if released
        self.assertEqual(sched.pending, [])
        self.assertEqual(rec.events, ["press", "double_tap"])

    def test_hold_timer_and_window_use_spec_constants(self):
        """The timers must be armed with the 0.3s hold and 0.45s window."""
        d, sched, clock, rec = make()
        d.press_down()
        self.assertEqual(sched.pending[0][1], HOLD_THRESHOLD_S)
        clock.advance(0.2)
        d.press_up()
        self.assertEqual(sched.pending[0][1], DOUBLE_CLICK_WINDOW_S)


if __name__ == "__main__":
    unittest.main()