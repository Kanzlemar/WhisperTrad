# Tests for the hotkey chord vocabulary module (hotkey_chord).
#
# The chord facts — modifier VK→flag tables, the match rule, the modifier-state
# updater, and the Qt capture translation — live in one pure module so the hook,
# the decision module and the Settings GUI cannot drift apart. All tests are
# synthetic key codes: no Win32, no Qt, no files, no globals.
import unittest

from hotkey_chord import (
    FLAG_LABELS,
    FLAG_NAMES,
    QT_MODIFIER_VK,
    VK_MODIFIER_FLAG,
    flag_for_vk,
    match,
    qt_key_to_vk,
    qt_modifier_vk,
    update_modifiers,
    vk_to_qt_key,
)

IDLE = {"ctrl": False, "alt": False, "shift": False, "win": False}


def default_hk():
    return {"ctrl": True, "alt": False, "shift": False, "win": True, "vk": 0x5B}


class FlagTableTest(unittest.TestCase):
    def test_four_modifier_flags(self):
        self.assertEqual(FLAG_NAMES, ("ctrl", "alt", "shift", "win"))

    def test_flag_for_vk_covers_every_modifier_vk(self):
        for vk in (0x11, 0xA2, 0xA3):            # VK_CONTROL / LCONTROL / RCONTROL
            self.assertEqual(flag_for_vk(vk), "ctrl")
        for vk in (0x5B, 0x5C):                  # VK_LWIN / VK_RWIN
            self.assertEqual(flag_for_vk(vk), "win")
        for vk in (0x12, 0xA4, 0xA5):            # VK_MENU / LMENU / RMENU
            self.assertEqual(flag_for_vk(vk), "alt")
        self.assertEqual(flag_for_vk(0x10), "shift")  # VK_SHIFT

    def test_flag_for_vk_non_modifier_is_none(self):
        self.assertIsNone(flag_for_vk(0x46))     # VK_F
        self.assertIsNone(flag_for_vk(0))

    def test_vk_modifier_flag_maps_capture_display_set(self):
        self.assertEqual(VK_MODIFIER_FLAG, {
            0x10: "shift", 0x11: "ctrl", 0x12: "alt", 0x5B: "win", 0x5C: "win",
        })

    def test_flag_labels(self):
        self.assertEqual(FLAG_LABELS, {
            "ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win",
        })


class UpdateModifiersTest(unittest.TestCase):
    def test_down_sets_flag(self):
        updated = update_modifiers(IDLE, "down", 0x11)
        self.assertTrue(updated["ctrl"])
        self.assertFalse(updated["alt"])

    def test_up_clears_flag(self):
        updated = update_modifiers({"ctrl": True, "alt": False,
                                    "shift": False, "win": False}, "up", 0x11)
        self.assertFalse(updated["ctrl"])

    def test_does_not_mutate_input(self):
        state = dict(IDLE)
        update_modifiers(state, "down", 0x5B)
        self.assertFalse(state["win"])           # input untouched
        self.assertTrue(update_modifiers(state, "down", 0x5B)["win"])

    def test_non_modifier_vk_leaves_state_alone(self):
        updated = update_modifiers(IDLE, "down", 0x46)
        self.assertEqual(updated, IDLE)


class MatchTest(unittest.TestCase):
    def test_requires_all_pressed_modifiers(self):
        hk = default_hk()
        self.assertTrue(match(hk, {"ctrl": True, "alt": False,
                                   "shift": False, "win": True}, 0x5B))
        self.assertFalse(match(hk, {"ctrl": True, "alt": False,
                                    "shift": False, "win": False}, 0x5B))

    def test_respects_base_vk(self):
        hk = default_hk()
        self.assertFalse(match(hk, {"ctrl": True, "alt": False,
                                    "shift": False, "win": True}, 0x41))
        self.assertTrue(match(hk, {"ctrl": True, "alt": False,
                                   "shift": False, "win": True}, 0x5B))

    def test_extra_pressed_modifier_blocks_fire(self):
        hk = default_hk()
        self.assertFalse(match(hk, {"ctrl": True, "alt": True,
                                    "shift": False, "win": True}, 0x5B))

    def test_configured_alt_and_shift_join_the_chord(self):
        hk = {"ctrl": False, "alt": True, "shift": True, "win": False, "vk": 0x46}
        self.assertTrue(match(hk, {"ctrl": False, "alt": True,
                                   "shift": True, "win": False}, 0x46))
        self.assertFalse(match(hk, {"ctrl": False, "alt": True,
                                    "shift": False, "win": False}, 0x46))

    def test_null_base_vk_matches_any_key(self):
        hk = {"ctrl": True, "alt": False, "shift": False, "win": False, "vk": None}
        self.assertTrue(match(hk, {"ctrl": True, "alt": False,
                                   "shift": False, "win": False}, 0x11))


class QtTranslationTest(unittest.TestCase):
    def test_qt_key_to_vk_translates_function_keys(self):
        self.assertEqual(qt_key_to_vk(0x01000030), 0x70)   # F1
        self.assertEqual(qt_key_to_vk(0x01000047), 0x87)   # F24

    def test_qt_key_to_vk_passes_unknown_keys_through(self):
        self.assertEqual(qt_key_to_vk(0x46), 0x46)

    def test_vk_to_qt_key_round_trips_and_passes_through(self):
        self.assertEqual(vk_to_qt_key(0x70), 0x01000030)
        self.assertEqual(vk_to_qt_key(0x46), 0x46)

    def test_qt_modifier_vk_maps_modifier_keys(self):
        self.assertEqual(qt_modifier_vk(0x01000011), (0x11, "ctrl"))   # Qt.Key_Control
        self.assertEqual(qt_modifier_vk(0x01000017), (0x12, "alt"))    # Qt.Key_Alt
        self.assertEqual(qt_modifier_vk(0x01000020), (0x10, "shift"))  # Qt.Key_Shift
        self.assertEqual(qt_modifier_vk(0x01000006), (0x5B, "win"))    # Qt.Key_Meta

    def test_qt_modifier_vk_unknown_is_none(self):
        self.assertIsNone(qt_modifier_vk(0x46))

    def test_qt_modifier_vk_table_shape(self):
        for vk, flag in QT_MODIFIER_VK.values():
            self.assertEqual(flag_for_vk(vk), flag)


if __name__ == "__main__":
    unittest.main()