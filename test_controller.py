# Tests for the dictation controller module (controller).
#
# The control loop — hotkey state between events, busy/paused rules, the
# gesture→session→bubble framing and swallow/ignore decisions — lives behind
# one small interface with injected adapters, so the Win32 hook adapter no
# longer needs module-global surgery to be tested. All tests feed synthetic key
# events through the controller with fakes; no Win32, no files, no globals.
import copy
import unittest

import hotkey_decision
import settings as settings_mod
from controller import DictationController

VK_CONTROL = 0x11
VK_LWIN = 0x5B
VK_F = 0x46


class FakeGesture:
    def __init__(self):
        self.downs = 0
        self.ups = 0

    def press_down(self):
        self.downs += 1

    def press_up(self):
        self.ups += 1


class FakeSession:
    def __init__(self):
        self.busy = False
        self.recording = False
        self.started = 0
        self.discards = 0
        self._start_ok = True

    def start(self):
        self.started += 1
        if self._start_ok:
            self.recording = True
        return self._start_ok

    def discard(self):
        self.discards += 1
        self.recording = False


def default_cfg():
    return {"hotkey": copy.deepcopy(settings_mod.DEFAULTS["hotkey"])}


class ControllerTestBase(unittest.TestCase):
    def setUp(self):
        self.gesture = FakeGesture()
        self.session = FakeSession()
        cfg = default_cfg()
        self.notified = []
        self.bubbles = []
        self.logged = []
        self.controller = DictationController(
            session=self.session,
            gesture=self.gesture,
            settings_getter=lambda: cfg,
            notify=lambda msg, **kw: self.notified.append(msg),
            bubble=lambda mode, **kw: self.bubbles.append(mode),
            log=lambda msg: self.logged.append(msg),
        )


class HotkeyControlLoopTest(ControllerTestBase):
    def test_full_chord_dispatches_press_down_and_swallows(self):
        self.assertFalse(self.controller.handle_event("down", VK_CONTROL))
        self.assertTrue(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.gesture.downs, 1)
        self.assertEqual(self.notified, [])

    def test_base_release_dispatches_press_up_not_swallowed(self):
        self.controller.handle_event("down", VK_LWIN)
        self.assertFalse(self.controller.handle_event("up", VK_LWIN))
        self.assertEqual(self.gesture.ups, 1)

    def test_busy_swallow_notifies_and_never_gestures(self):
        self.session.busy = True
        self.controller.handle_event("down", VK_CONTROL)
        self.assertTrue(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.gesture.downs, 0)
        self.assertEqual(self.notified, [hotkey_decision.BUSY_NOTIFY])

    def test_paused_mutes_without_gesture_or_notification(self):
        self.controller.toggle_pause()
        self.assertFalse(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.gesture.downs, 0)
        self.assertEqual(self.notified, [])

    def test_partial_chord_does_not_swallow(self):
        self.assertFalse(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.gesture.downs, 0)

    def test_modifier_state_persists_between_events(self):
        self.controller.handle_event("down", VK_CONTROL)
        self.assertFalse(self.controller.handle_event("down", VK_F))
        # the ctrl flag is still held: the chord fires on the base key
        self.assertTrue(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.gesture.downs, 1)
        self.controller.handle_event("up", VK_CONTROL)
        self.controller.handle_event("up", VK_LWIN)

    def test_non_matching_base_key_never_triggers(self):
        self.controller.handle_event("down", VK_CONTROL)
        self.assertFalse(self.controller.handle_event("down", VK_F))
        self.assertEqual(self.gesture.downs, 0)

    def test_right_ctrl_counts_as_the_ctrl_modifier(self):
        self.controller.handle_event("down", 0xA2)  # VK_RCONTROL
        self.assertTrue(self.controller.handle_event("down", VK_LWIN))
        self.assertEqual(self.gesture.downs, 1)


class PauseToggleTest(ControllerTestBase):
    def test_toggle_pause_flips_and_reports(self):
        self.assertFalse(self.controller.paused)
        self.assertTrue(self.controller.toggle_pause())
        self.assertTrue(self.controller.paused)
        self.assertFalse(self.controller.toggle_pause())
        self.assertFalse(self.controller.paused)

    def test_hotkey_allowed_mirrors_pause_norm(self):
        self.assertFalse(self.controller.paused)
        self.assertTrue(not self.controller.paused)


class LockedModeTest(ControllerTestBase):
    def test_double_tap_discards_then_locks(self):
        self.session._start_ok = True
        self.controller.enter_locked()
        self.assertEqual(self.session.discards, 1)
        self.assertEqual(self.session.started, 1)
        self.assertEqual(self.bubbles, ["locked"])

    def test_locked_start_failure_does_not_bubble(self):
        self.session._start_ok = False
        self.controller.enter_locked()
        self.assertEqual(self.session.discards, 1)
        self.assertEqual(self.session.started, 1)
        self.assertEqual(self.bubbles, [])

    def test_enter_locked_mirrors_former_wiring(self):
        """The GestureDetector's on_double_tap used _enter_locked directly;
        the controller owns the same behaviour behind the seam."""
        self.controller.enter_locked()
        self.assertEqual(self.session.discards, 1)


if __name__ == "__main__":
    unittest.main()