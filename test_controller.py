# Tests for the dictation controller module (controller).
#
# The control loop — hotkey state between events, busy/paused rules, the
# gesture timing, session lifecycle and bubble framing — lives behind one
# small interface with injected adapters. All tests feed synthetic key
# events through the controller with fakes; no Win32, no files, no globals.
import copy
import unittest

import settings as settings_mod
import timing
from controller import (
    BUSY_NOTIFY,
    DOUBLE_CLICK_WINDOW_S,
    HOLD_THRESHOLD_S,
    OPENING_NOTIFY,
    WARMING_UP_NOTIFY,
    DictationController,
)

VK_CONTROL = 0x11
VK_LWIN = 0x5B
VK_MENU = 0x12
VK_SHIFT = 0x10
VK_F = 0x46


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def advance(self, dt):
        self.t += dt


class FakeScheduler:
    """Timers are recorded and fired deterministically."""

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

    def fire_all(self):
        fired = 0
        while self.pending:
            self._fire(self.pending[0][0])
            fired += 1
        return fired

    def _fire(self, handle):
        for i, p in enumerate(self.pending):
            if p[0] == handle:
                self.pending.pop(i)
                p[2]()
                return handle
        return None


class FakeSession:
    def __init__(self):
        self.busy = False
        self.recording = False
        self.state = "idle"
        self.started = 0
        self.stops = 0
        self.discards = 0
        self.opening_cancels = 0
        self.pending_ready = None
        self._start_ok = True
        self._defer = False     # simulate a mic that opens slowly
        self._opening_in_flight = False

    def start(self):
        self.started += 1
        if self._start_ok:
            self.recording = True
            self.state = "recording"
        return self._start_ok

    def start_async(self, on_ready=None):
        if self.busy or self.recording or self._opening_in_flight:
            return False
        if self._defer:
            self.state = "opening"
            self._opening_in_flight = True
            self.pending_ready = on_ready
            return True
        ok = self.start()
        if ok and on_ready is not None:
            on_ready()
        return ok

    def finish_opening(self):
        """Simulate the worker landing: flip to recording and call back."""
        self._opening_in_flight = False
        self.state = "recording"
        self.recording = True
        ready, self.pending_ready = self.pending_ready, None
        if ready is not None:
            ready()

    def stop_if_opening(self):
        if self.state != "opening":
            return False
        self.state = "idle"
        self.recording = False
        self.pending_ready = None
        self.opening_cancels += 1
        return True

    def stop_and_deliver(self):
        self.stops += 1
        self.recording = False
        self.state = "idle"

    def discard(self):
        self.discards += 1
        self.recording = False
        self.state = "idle"


def default_cfg():
    return {"hotkey": copy.deepcopy(settings_mod.DEFAULTS["hotkey"])}


class ControllerTestBase(unittest.TestCase):
    def setUp(self):
        self.session = FakeSession()
        self.cfg = default_cfg()
        self.notified = []
        self.bubbles = []
        self.logged = []
        self.clock = FakeClock()
        self.scheduler = FakeScheduler()

        self.controller = DictationController(
            session=self.session,
            settings_getter=lambda: self.cfg,
            notify=lambda msg, **kw: self.notified.append(msg),
            bubble=lambda mode, **kw: self.bubbles.append(mode),
            log=lambda msg: self.logged.append(msg),
            schedule=self.scheduler.schedule,
            cancel=self.scheduler.cancel,
            now=self.clock.now,
        )


class ChordMatchingTest(ControllerTestBase):
    def test_full_chord_down_swallows_and_starts_session(self):
        self.assertFalse(self.controller.handle_event("down", VK_CONTROL))
        self.assertTrue(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.session.started, 1)
        self.assertEqual(self.notified, [])

    def test_partial_chord_does_not_swallow_or_start(self):
        self.assertFalse(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.session.started, 0)

    def test_modifier_state_persists_between_events(self):
        self.controller.handle_event("down", VK_CONTROL)
        self.assertFalse(self.controller.handle_event("down", VK_F))
        # Ctrl is still held; base key matches chord
        self.assertTrue(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.session.started, 1)

    def test_non_matching_base_key_never_triggers(self):
        self.controller.handle_event("down", VK_CONTROL)
        self.assertFalse(self.controller.handle_event("down", VK_F))
        self.assertEqual(self.session.started, 0)

    def test_right_ctrl_counts_as_the_ctrl_modifier(self):
        self.controller.handle_event("down", 0xA2)  # VK_RCONTROL
        self.assertTrue(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.session.started, 1)

    def test_alt_and_shift_modifiers_tracked(self):
        self.assertFalse(self.controller.handle_event("down", VK_MENU))
        self.assertFalse(self.controller.handle_event("down", VK_SHIFT))
        # Extra modifiers held -> Ctrl+Win should not match
        self.controller.handle_event("down", VK_CONTROL)
        self.assertFalse(self.controller.handle_event("down", VK_LWIN))

    def test_custom_hotkey_configuration(self):
        self.cfg["hotkey"]["vk"] = VK_F
        self.controller.handle_event("down", VK_CONTROL)
        self.assertFalse(self.controller.handle_event("down", VK_LWIN))
        self.assertTrue(self.controller.handle_event("down", VK_F))
        self.assertEqual(self.session.started, 1)


class BusyAndPauseGuardTest(ControllerTestBase):
    def test_busy_swallows_down_and_notifies_without_starting(self):
        self.session.busy = True
        self.controller.handle_event("down", VK_CONTROL)
        self.assertTrue(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.session.started, 0)
        self.assertEqual(self.notified, [BUSY_NOTIFY])

    def test_warming_up_swallows_down_and_reports_loading(self):
        self.session.warming_up = True
        self.controller.handle_event("down", VK_CONTROL)
        self.assertTrue(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.session.started, 0)
        self.assertEqual(self.notified, [WARMING_UP_NOTIFY])

    def test_warming_up_message_wins_over_busy(self):
        self.session.warming_up = True
        self.session.busy = True
        self.controller.handle_event("down", VK_CONTROL)
        self.assertTrue(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.notified, [WARMING_UP_NOTIFY])

    def test_paused_mutes_without_starting_or_notifying(self):
        self.controller.toggle_pause()
        self.controller.handle_event("down", VK_CONTROL)
        self.assertFalse(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.session.started, 0)
        self.assertEqual(self.notified, [])

    def test_toggle_pause_flips_and_reports(self):
        self.assertFalse(self.controller.paused)
        self.assertTrue(self.controller.toggle_pause())
        self.assertTrue(self.controller.paused)
        self.assertFalse(self.controller.toggle_pause())
        self.assertFalse(self.controller.paused)


class GestureTimingTest(ControllerTestBase):
    def test_hold_to_talk_workflow(self):
        # Hold Ctrl+Win down
        self.controller.handle_event("down", VK_CONTROL)
        self.assertTrue(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.session.started, 1)

        # Time advances beyond hold threshold (0.3s)
        self.clock.advance(0.35)

        # Release base key -> triggers stop_and_deliver
        self.assertFalse(self.controller.handle_event("up", VK_LWIN))
        self.assertEqual(self.session.stops, 1)
        self.assertEqual(self.session.discards, 0)

    def test_hold_timer_bubbles_recording_hint(self):
        self.controller.handle_event("down", VK_CONTROL)
        self.controller.handle_event("down", VK_LWIN)

        # Hold timer fires while still pressed
        self.scheduler.fire_all()
        self.assertIn("recording", self.bubbles)

    def test_short_tap_alone_discards_after_window(self):
        # Quick tap (< 0.3s)
        self.controller.handle_event("down", VK_CONTROL)
        self.controller.handle_event("down", VK_LWIN)
        self.clock.advance(0.1)
        self.controller.handle_event("up", VK_LWIN)

        # Not delivered yet, waiting for possible second tap
        self.assertEqual(self.session.stops, 0)
        self.assertEqual(self.session.discards, 0)

        # Window expires (0.45s)
        self.scheduler.fire_all()
        self.assertEqual(self.session.discards, 1)
        self.assertEqual(self.session.stops, 0)

    def test_double_tap_enters_locked_mode(self):
        self.controller.handle_event("down", VK_CONTROL)

        # Tap 1
        self.controller.handle_event("down", VK_LWIN)
        self.clock.advance(0.1)
        self.controller.handle_event("up", VK_LWIN)

        # Tap 2 inside window (< 0.45s)
        self.clock.advance(0.15)
        self.assertTrue(self.controller.handle_event("down", VK_LWIN))

        # First tap discarded, new locked session started
        self.assertEqual(self.session.discards, 1)
        self.assertEqual(self.session.started, 2)
        self.assertEqual(self.bubbles, ["locked"])

        # Releasing Tap 2 does not stop locked session
        self.controller.handle_event("up", VK_LWIN)
        self.assertEqual(self.session.stops, 0)

        # Tap 3 stops locked recording and delivers
        self.assertTrue(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.session.stops, 1)

    def test_key_repeat_ignored_while_held(self):
        self.controller.handle_event("down", VK_CONTROL)
        self.controller.handle_event("down", VK_LWIN)
        self.assertEqual(self.session.started, 1)

        # OS key repeat
        self.controller.handle_event("down", VK_LWIN)
        self.assertEqual(self.session.started, 1)

    def test_base_release_asymmetry(self):
        # Base key up without prior down matches hook contract
        self.assertFalse(self.controller.handle_event("up", VK_LWIN))
        # Non-base key up is ignored
        self.assertFalse(self.controller.handle_event("up", VK_CONTROL))


class SlowOpenTest(ControllerTestBase):
    """ADR-0007: a slow mic open must be honest and must not fake a hold."""

    def setUp(self):
        super().setUp()
        self.session._defer = True

    def test_hold_gate_shows_opening_when_the_mic_is_not_ready(self):
        self.controller.handle_event("down", VK_CONTROL)
        self.controller.handle_event("down", VK_LWIN)
        self.scheduler.fire_all()          # the 300 ms gate passes
        self.assertNotIn("recording", self.bubbles)
        self.assertIn("text", self.bubbles)

    def test_recording_bubble_lands_when_the_open_completes(self):
        self.controller.handle_event("down", VK_CONTROL)
        self.controller.handle_event("down", VK_LWIN)
        self.scheduler.fire_all()
        self.session.finish_opening()
        self.assertIn("recording", self.bubbles)

    def test_release_while_opening_drops_the_press(self):
        self.controller.handle_event("down", VK_CONTROL)
        self.controller.handle_event("down", VK_LWIN)
        self.clock.advance(0.05)           # released well inside the open
        self.controller.handle_event("up", VK_LWIN)
        self.assertEqual(self.session.opening_cancels, 1)
        self.assertEqual(self.session.stops, 0)     # no phantom hold
        self.assertEqual(self.session.discards, 0)  # the cancel owns it

    def test_release_after_the_open_still_stops_normally(self):
        self.controller.handle_event("down", VK_CONTROL)
        self.controller.handle_event("down", VK_LWIN)
        self.clock.advance(0.4)
        self.session.finish_opening()
        self.controller.handle_event("up", VK_LWIN)
        self.assertEqual(self.session.stops, 1)

    def test_retry_while_the_previous_open_is_still_in_flight_is_refused(self):
        self.controller.handle_event("down", VK_CONTROL)
        self.controller.handle_event("down", VK_LWIN)
        self.controller.handle_event("up", VK_LWIN)      # cancels the press
        self.notified.clear()
        self.controller.handle_event("down", VK_LWIN)    # the retry
        self.assertEqual(self.session.started, 0)        # no second open
        self.assertIn(OPENING_NOTIFY, self.notified)


class LockedModeTimingTest(ControllerTestBase):
    """Ticket 01: a locked-mode dictation is measured like any other press."""

    def setUp(self):
        super().setUp()
        timing.reset()

    def tearDown(self):
        timing.reset()

    def _enter_locked(self):
        self.controller.handle_event("down", VK_CONTROL)
        self.controller.handle_event("down", VK_LWIN)      # tap 1
        self.clock.advance(0.1)
        self.controller.handle_event("up", VK_LWIN)
        self.clock.advance(0.15)
        self.controller.handle_event("down", VK_LWIN)      # tap 2 -> locked

    def test_locked_dictation_emits_one_press_summary(self):
        self._enter_locked()
        summaries = [line for line in self.logged if line.startswith("T press")]
        self.assertEqual(len(summaries), 1)

    def test_locked_dictation_keeps_locked_bubble_when_async_open_lands(self):
        # Regression (b1b880c): with async start, enter_locked() paints
        # "locked" (violet) first and the worker's _opened() callback lands
        # ~20ms later. _opened() must not overwrite "locked" with "recording"
        # (cyan) — it only closes the press timing record.
        self.session._defer = True
        self.controller.handle_event("down", VK_CONTROL)
        self.controller.handle_event("down", VK_LWIN)      # tap 1 down
        self.session.finish_opening()                      # tap 1 mic opens
        self.clock.advance(0.1)
        self.controller.handle_event("up", VK_LWIN)        # tap 1 up -> WAIT
        self.clock.advance(0.15)
        self.controller.handle_event("down", VK_LWIN)      # tap 2 -> LOCKED
        self.assertEqual(self.bubbles, ["locked"])
        self.session.finish_opening()                      # tap 2 mic opens
        self.assertEqual(self.bubbles, ["locked"])
        summaries = [line for line in self.logged if line.startswith("T press")]
        self.assertEqual(len(summaries), 1)


if __name__ == "__main__":
    unittest.main()
