# Tests for the pure hotkey decision module (hotkey_decision).
#
# The app's core decision — "does this Ctrl+Win down/up sequence record ->
# transcribe -> deliver, does the busy guard swallow the key, when does the
# gesture get a press_up" — lives here as a pure function of its inputs. All
# tests are synthetic key events: no Win32, no file, no gestures, no globals.
import copy
import unittest

import settings as settings_mod
from hotkey_decision import (
    ACTION_IGNORE,
    ACTION_PRESS_DOWN,
    ACTION_PRESS_UP,
    ACTION_SWALLOW,
    decide,
)

# Win32 virtual-key codes (pure data in this module).
VK_CONTROL = 0x11
VK_LWIN = 0x5B
VK_MENU = 0x12
VK_SHIFT = 0x10
VK_F = 0x46

IDLE = {"ctrl": False, "alt": False, "shift": False, "win": False}


def default_hk():
    return copy.deepcopy(settings_mod.DEFAULTS["hotkey"])


class DefaultHotkeyTest(unittest.TestCase):
    def test_full_chord_sequence_presses_down_then_up(self):
        hk = default_hk()
        state = IDLE
        action, state = decide("down", VK_CONTROL, state, hk, False, False)
        self.assertEqual(action, ACTION_IGNORE)
        self.assertTrue(state["ctrl"])

        action, state = decide("down", VK_LWIN, state, hk, False, False)
        self.assertEqual(action, ACTION_PRESS_DOWN)
        self.assertTrue(state["win"])

        action, state = decide("up", VK_LWIN, state, hk, False, False)
        self.assertEqual(action, ACTION_PRESS_UP)
        self.assertFalse(state["win"])

        action, state = decide("up", VK_CONTROL, state, hk, False, False)
        self.assertEqual(action, ACTION_IGNORE)
        self.assertFalse(state["ctrl"])

    def test_modifier_release_updates_state(self):
        hk = default_hk()
        state = IDLE
        _, state = decide("down", VK_CONTROL, state, hk, False, False)
        _, state = decide("up", VK_CONTROL, state, hk, False, False)
        self.assertFalse(state["ctrl"])

    def test_partial_modifiers_do_not_match(self):
        hk = default_hk()
        state = IDLE
        action, state = decide("down", VK_LWIN, state, hk, False, False)
        self.assertEqual(action, ACTION_IGNORE)  # ctrl not held
        self.assertTrue(state["win"])

    def test_alt_and_shift_are_tracked_not_matched(self):
        hk = default_hk()
        state = IDLE
        action, state = decide("down", VK_MENU, state, hk, False, False)
        self.assertTrue(state["alt"])
        self.assertEqual(action, ACTION_IGNORE)
        action, state = decide("down", VK_SHIFT, state, hk, False, False)
        self.assertTrue(state["shift"])


class BusyGuardTest(unittest.TestCase):
    def test_busy_swallows_a_full_chord_down(self):
        hk = default_hk()
        state = IDLE
        _, state = decide("down", VK_CONTROL, state, hk, busy=True, paused=False)
        action, state = decide("down", VK_LWIN, state, hk, busy=True, paused=False)
        self.assertEqual(action, ACTION_SWALLOW)

    def test_busy_non_matching_key_is_ignored_not_swallowed(self):
        hk = default_hk()
        state = IDLE
        action, state = decide("down", VK_F, state, hk, busy=True, paused=False)
        self.assertEqual(action, ACTION_IGNORE)

    def test_busy_up_still_fires_press_up(self):
        """The busy guard covers the down side only; base-key up stays press_up."""

        hk = default_hk()
        state = IDLE
        action, state = decide("up", VK_LWIN, state, hk, busy=True, paused=False)
        self.assertEqual(action, ACTION_PRESS_UP)

    def test_busy_swallow_notification_is_pinned_here(self):
        from hotkey_decision import BUSY_NOTIFY
        self.assertEqual(BUSY_NOTIFY, "Still processing, please wait...")


class PauseTest(unittest.TestCase):
    def test_paused_mutes_match_and_up(self):
        hk = default_hk()
        state = IDLE
        _, state = decide("down", VK_CONTROL, state, hk, False, paused=True)
        action, state = decide("down", VK_LWIN, state, hk, False, paused=True)
        self.assertEqual(action, ACTION_IGNORE)
        action, state = decide("up", VK_LWIN, state, hk, False, paused=True)
        self.assertEqual(action, ACTION_IGNORE)
        self.assertFalse(state["win"])  # modifiers still track releases
        self.assertTrue(state["ctrl"])  # ...even while paused


class PressUpAsymmetryTest(unittest.TestCase):
    def test_bare_base_key_up_fires_without_prior_match(self):
        """A base-key release fires press_up even when the full chord was never
        held — the current behaviour is the contract."""
        hk = default_hk()
        state = IDLE
        action, state = decide("up", VK_LWIN, state, hk, False, False)
        self.assertEqual(action, ACTION_PRESS_UP)

    def test_release_of_a_non_base_key_is_ignored(self):
        hk = default_hk()
        state = IDLE
        action, state = decide("up", VK_CONTROL, state, hk, False, False)
        self.assertEqual(action, ACTION_IGNORE)


class HotkeyConfigTest(unittest.TestCase):
    def test_ctrl_win_with_non_default_base_passes_to_a_different_key(self):
        """A hotkey pinned to Ctrl+F never matches a Ctrl+Win chord, and does match Ctrl+F."""

        hk = default_hk()
        hk["vk"] = VK_F
        state = IDLE
        _, state = decide("down", VK_CONTROL, state, hk, False, False)
        action, state = decide("down", VK_LWIN, state, hk, False, False)
        self.assertEqual(action, ACTION_IGNORE)
        action, state = decide("down", VK_F, state, hk, False, False)
        self.assertEqual(action, ACTION_PRESS_DOWN)

    def test_idle_state_is_not_mutated_by_decide(self):
        hk = default_hk()
        state = {"ctrl": False, "alt": False, "shift": False, "win": False}
        _, updated = decide("down", VK_CONTROL, state, hk, False, False)
        self.assertFalse(state["ctrl"])        # input untouched
        self.assertTrue(updated["ctrl"])       # output carries the change


if __name__ == "__main__":
    unittest.main()