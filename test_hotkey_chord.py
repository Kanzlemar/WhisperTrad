# Tests for the hotkey chord vocabulary module (hotkey_chord).
#
# The chord facts — modifier VK→flag tables, the match rule, the modifier-state
# updater, and the Qt capture translation — live in one pure module so the hook,
# the decision module and the Settings GUI cannot drift apart. Tests are
# synthetic key codes: no Win32, no files, no globals. The Qt6 contract class
# only imports the real PySide6 Qt::Key constants to pin the numeric tables.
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
        self.assertEqual(qt_modifier_vk(0x01000021), (0x11, "ctrl"))   # Qt.Key_Control
        self.assertEqual(qt_modifier_vk(0x01000023), (0x12, "alt"))    # Qt.Key_Alt
        self.assertEqual(qt_modifier_vk(0x01000020), (0x10, "shift"))  # Qt.Key_Shift
        self.assertEqual(qt_modifier_vk(0x01000022), (0x5B, "win"))    # Qt.Key_Meta

    def test_qt5_modifier_numeric_codes_are_not_modifiers(self):
        # In Qt 6 these codes are End, PageDown and Insert.
        for old_qt5_code in (0x01000011, 0x01000017, 0x01000006):
            self.assertIsNone(qt_modifier_vk(old_qt5_code))

    def test_qt_modifier_vk_unknown_is_none(self):
        self.assertIsNone(qt_modifier_vk(0x46))

    def test_qt_modifier_vk_table_shape(self):
        for vk, flag in QT_MODIFIER_VK.values():
            self.assertEqual(flag_for_vk(vk), flag)


class Qt6ConstantContractTest(unittest.TestCase):
    """The tables agree with the real PySide6 (Qt 6) Qt::Key constants."""

    def test_qt_modifier_constants_map(self):
        from PySide6.QtCore import Qt
        self.assertEqual(qt_modifier_vk(int(Qt.Key.Key_Control)),
                         (0x11, "ctrl"))
        self.assertEqual(qt_modifier_vk(int(Qt.Key.Key_Alt)),
                         (0x12, "alt"))
        self.assertEqual(qt_modifier_vk(int(Qt.Key.Key_Shift)),
                         (0x10, "shift"))
        self.assertEqual(qt_modifier_vk(int(Qt.Key.Key_Meta)),
                         (0x5B, "win"))

    def test_qt_modifier_table_does_not_swallow_base_keys(self):
        from PySide6.QtCore import Qt
        for name in ("Key_End", "Key_PageDown", "Key_Insert"):
            self.assertIsNone(qt_modifier_vk(int(getattr(Qt.Key, name))), name)

    def test_qt_key_to_vk_uses_qt6_constants(self):
        from PySide6.QtCore import Qt
        self.assertEqual(qt_key_to_vk(int(Qt.Key.Key_Return)), 0x0D)
        self.assertEqual(qt_key_to_vk(int(Qt.Key.Key_Enter)), 0x0D)
        self.assertEqual(qt_key_to_vk(int(Qt.Key.Key_Escape)), 0x1B)
        self.assertEqual(qt_key_to_vk(int(Qt.Key.Key_Backspace)), 0x08)
        self.assertEqual(qt_key_to_vk(int(Qt.Key.Key_Tab)), 0x09)
        self.assertEqual(qt_key_to_vk(int(Qt.Key.Key_Space)), 0x20)
        self.assertEqual(qt_key_to_vk(int(Qt.Key.Key_End)), 0x23)
        self.assertEqual(qt_key_to_vk(int(Qt.Key.Key_PageDown)), 0x22)
        self.assertEqual(qt_key_to_vk(int(Qt.Key.Key_Insert)), 0x2D)
        self.assertEqual(qt_key_to_vk(int(Qt.Key.Key_F1)), 0x70)
        self.assertEqual(qt_key_to_vk(int(Qt.Key.Key_F24)), 0x87)

    def test_vk_to_qt_key_uses_qt6_constants(self):
        from PySide6.QtCore import Qt
        self.assertEqual(vk_to_qt_key(0x10), int(Qt.Key.Key_Shift))
        self.assertEqual(vk_to_qt_key(0x11), int(Qt.Key.Key_Control))
        self.assertEqual(vk_to_qt_key(0x12), int(Qt.Key.Key_Alt))
        self.assertEqual(vk_to_qt_key(0x5B), int(Qt.Key.Key_Meta))
        self.assertEqual(vk_to_qt_key(0x5C), int(Qt.Key.Key_Meta))
        self.assertEqual(vk_to_qt_key(0x0D), int(Qt.Key.Key_Return))
        self.assertEqual(vk_to_qt_key(0x1B), int(Qt.Key.Key_Escape))
        self.assertEqual(vk_to_qt_key(0x08), int(Qt.Key.Key_Backspace))
        self.assertEqual(vk_to_qt_key(0x09), int(Qt.Key.Key_Tab))
        self.assertEqual(vk_to_qt_key(0x20), int(Qt.Key.Key_Space))
        self.assertEqual(vk_to_qt_key(0x23), int(Qt.Key.Key_End))
        self.assertEqual(vk_to_qt_key(0x22), int(Qt.Key.Key_PageDown))
        self.assertEqual(vk_to_qt_key(0x2D), int(Qt.Key.Key_Insert))
        self.assertEqual(vk_to_qt_key(0x70), int(Qt.Key.Key_F1))
        self.assertEqual(vk_to_qt_key(0x87), int(Qt.Key.Key_F24))


if __name__ == "__main__":
    unittest.main()
