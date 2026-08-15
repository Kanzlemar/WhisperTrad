# hotkey_decision.py - pure hotkey policy: key event + modifier state + hotkey
# config + busy/paused in, one action + updated modifier state out. Extracted
# from the Win32 hook callback so match-and-swallow rules are testable with
# synthetic events (no Win32, no file, no globals).
import settings as settings_mod

ACTION_PRESS_DOWN = "press_down"
ACTION_PRESS_UP = "press_up"
ACTION_SWALLOW = "swallow"
ACTION_IGNORE = "ignore"

# The busy-swallow notification, pinned here so the rule lives with the module.
BUSY_NOTIFY = "Still processing, please wait..."

# Virtual-key codes that track each modifier flag (Win32 values, pure data).
_CTRL_VKS = (0x11, 0xA2, 0xA3)    # VK_CONTROL, VK_LCONTROL, VK_RCONTROL
_WIN_VKS = (0x5B, 0x5C)           # VK_LWIN, VK_RWIN
_ALT_VKS = (0x12, 0xA4, 0xA5)     # VK_MENU, VK_LMENU, VK_RMENU
_SHIFT_VKS = (0x10,)              # VK_SHIFT


def _update_modifiers(mods, event_kind, vk):
    """Copy `mods` and flip the flag the key belongs to for this event."""
    updated = dict(mods)
    pressed = event_kind == "down"
    if vk in _CTRL_VKS:
        updated["ctrl"] = pressed
    elif vk in _WIN_VKS:
        updated["win"] = pressed
    elif vk in _ALT_VKS:
        updated["alt"] = pressed
    elif vk in _SHIFT_VKS:
        updated["shift"] = pressed
    return updated


def decide(event_kind, vk, mods, hotkey_cfg, busy, paused):
    """Decide what the hook must do with one key event.

    Args:
        event_kind: "down" or "up".
        vk: the virtual-key code (a Win32 integer, pure data here).
        mods: the current modifier-state dict (ctrl/alt/shift/win bools).
        hotkey_cfg: the settings "hotkey" dict (modifier flags + base `vk`).
        busy: True while the session's delivery pipeline is running.
        paused: True while the hotkey is muted (暫停錄音).

    Returns:
        (action, updated_mods): one of the ACTION_* constants plus the
        modifier state to carry into the next event. The input `mods` dict is
        never mutated.
    """
    updated = _update_modifiers(mods, event_kind, vk)

    if paused:
        return ACTION_IGNORE, updated

    if event_kind == "down":
        if not settings_mod.hotkey_match(hotkey_cfg, updated, vk):
            return ACTION_IGNORE, updated
        if busy:
            return ACTION_SWALLOW, updated
        return ACTION_PRESS_DOWN, updated

    if event_kind == "up":
        # press_up asymmetry: a bare base-key release fires press_up even when
        # the full chord isn't held (matches hook_proc exactly).
        if vk == hotkey_cfg["vk"]:
            return ACTION_PRESS_UP, updated
        return ACTION_IGNORE, updated

    return ACTION_IGNORE, updated