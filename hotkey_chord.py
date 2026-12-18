# hotkey_chord.py - the hotkey chord vocabulary, in one pure module.
#
# Every chord fact lives here so the hook, the decision module and the Settings
# GUI cannot drift apart: the modifier VK->flag tables, the match rule, the
# modifier-state updater, and the Qt capture translation (key codes, not Qt
# objects). Pure data + pure functions: no Win32, no Qt, no settings, no files.
#
# The chord is "modifiers + base key": each modifier flag has a set of VK codes
# (left/right variants), and the base key is the remaining VK. `match` enforces
# exactly the configured flags plus the base VK; `update_modifiers` tracks which
# flags are currently held between events.

FLAG_NAMES = ("ctrl", "alt", "shift", "win")

# VK codes that track each modifier flag (Win32 values, pure data).
CTRL_VKS = (0x11, 0xA2, 0xA3)    # VK_CONTROL, VK_LCONTROL, VK_RCONTROL
WIN_VKS = (0x5B, 0x5C)           # VK_LWIN, VK_RWIN
ALT_VKS = (0x12, 0xA4, 0xA5)     # VK_MENU, VK_LMENU, VK_RMENU
SHIFT_VKS = (0x10,)              # VK_SHIFT

MODIFIER_VKS = {
    "ctrl": CTRL_VKS,
    "win": WIN_VKS,
    "alt": ALT_VKS,
    "shift": SHIFT_VKS,
}

# The capture-display set: modifier VKs whose flag name can serve as the label.
VK_MODIFIER_FLAG = {
    0x10: "shift",
    0x11: "ctrl",
    0x12: "alt",
    0x5B: "win",
    0x5C: "win",
}

# Display labels for the modifier flags (capture UI and settings labels).
FLAG_LABELS = {
    "ctrl": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "win": "Win",
}

# Qt.Key -> Windows virtual-key code for keys where the numeric values differ.
# The numeric keys are Qt 6's Qt::Key values (PySide6 6.x). Qt 5's old
# numeric values collide with different Qt 6 keys (e.g. 0x01000011 is now
# Key_End, not Key_Control) and must not be used here.
QT_KEY_TO_VK = {
    0x01000004: 0x0D,  # Key_Return
    0x01000005: 0x0D,  # Key_Enter (numpad)
    0x01000000: 0x1B,  # Key_Escape
    0x01000003: 0x08,  # Key_Backspace
    0x01000001: 0x09,  # Key_Tab
    0x00000020: 0x20,  # Key_Space
    0x01000011: 0x23,  # Key_End
    0x01000017: 0x22,  # Key_PageDown (VK_NEXT)
    0x01000006: 0x2D,  # Key_Insert
    0x01000030: 0x70, 0x01000031: 0x71, 0x01000032: 0x72, 0x01000033: 0x73,
    0x01000034: 0x74, 0x01000035: 0x75, 0x01000036: 0x76, 0x01000037: 0x77,
    0x01000038: 0x78, 0x01000039: 0x79, 0x0100003A: 0x7A, 0x0100003B: 0x7B,
    0x0100003C: 0x7C, 0x0100003D: 0x7D, 0x0100003E: 0x7E, 0x0100003F: 0x7F,
    0x01000040: 0x80, 0x01000041: 0x81, 0x01000042: 0x82, 0x01000043: 0x83,
    0x01000044: 0x84, 0x01000045: 0x85, 0x01000046: 0x86, 0x01000047: 0x87,
}  # F1..F24

# Windows VK -> Qt::Key code: the inverse of QT_KEY_TO_VK plus the modifier
# keys. Used to render a stored VK back into a human name via QKeySequence.
# VK_RETURN renders as Qt.Key_Return rather than its keypad twin Key_Enter.
VK_TO_QT_KEY = {vk: qt for qt, vk in QT_KEY_TO_VK.items()
                if qt != 0x01000005}
VK_TO_QT_KEY.update({
    0x10: 0x01000020,  # VK_SHIFT   -> Qt.Key_Shift
    0x11: 0x01000021,  # VK_CONTROL -> Qt.Key_Control
    0x12: 0x01000023,  # VK_MENU    -> Qt.Key_Alt
    0x5B: 0x01000022,  # VK_LWIN    -> Qt.Key_Meta
    0x5C: 0x01000022,  # VK_RWIN    -> Qt.Key_Meta
})

# Qt modifier key -> (VK, flag). The capture UI treats these as modifiers,
# never as the base key.
QT_MODIFIER_VK = {
    0x01000021: (0x11, "ctrl"),   # Qt.Key_Control
    0x01000023: (0x12, "alt"),    # Qt.Key_Alt
    0x01000020: (0x10, "shift"),  # Qt.Key_Shift
    0x01000022: (0x5B, "win"),    # Qt.Key_Meta
}


def flag_for_vk(vk):
    """The modifier flag a VK code belongs to, or None for non-modifiers."""
    for flag, vks in MODIFIER_VKS.items():
        if vk in vks:
            return flag
    return None


def update_modifiers(mods, event_kind, vk):
    """Copy `mods` and flip the flag the key belongs to for this event.

    `event_kind` is "down" or "up"; a non-modifier VK leaves the state alone.
    The input dict is never mutated.
    """
    updated = dict(mods)
    flag = flag_for_vk(vk)
    if flag is not None:
        updated[flag] = event_kind == "down"
    return updated


def match(hotkey_cfg, pressed, vk):
    """True when every configured modifier is held and none extra, and `vk` matches."""
    if hotkey_cfg["vk"] is not None and vk != hotkey_cfg["vk"]:
        return False
    expected = {flag: bool(hotkey_cfg.get(flag, False)) for flag in FLAG_NAMES}
    for flag in FLAG_NAMES:
        if bool(pressed.get(flag, False)) != expected[flag]:
            return False
    return True


def qt_key_to_vk(qt_key):
    """The Windows virtual-key code for a captured Qt key (pass-through if unknown)."""
    return QT_KEY_TO_VK.get(qt_key, qt_key)


def vk_to_qt_key(vk):
    """The Qt::Key code rendering a VK (pass-through if unknown)."""
    return VK_TO_QT_KEY.get(vk, vk)


def qt_modifier_vk(qt_key):
    """The (VK, flag) pair for a Qt modifier key, or None."""
    return QT_MODIFIER_VK.get(qt_key)
