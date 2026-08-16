# hotkey_decision.py - pure hotkey policy: key event + modifier state + hotkey
# config + busy/paused in, one action + updated modifier state out. Extracted
# from the Win32 hook callback so match-and-swallow rules are testable with
# synthetic events (no Win32, no file, no globals).
#
# The chord facts (VK->flag tables, match rule, modifier state updates) live in
# the hotkey_chord module; this module only decides what the hook must do.
import hotkey_chord

ACTION_PRESS_DOWN = "press_down"
ACTION_PRESS_UP = "press_up"
ACTION_SWALLOW = "swallow"
ACTION_IGNORE = "ignore"

# The busy-swallow notification, pinned here so the rule lives with the module.
BUSY_NOTIFY = "Still processing, please wait..."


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
    updated = hotkey_chord.update_modifiers(mods, event_kind, vk)

    if paused:
        return ACTION_IGNORE, updated

    if event_kind == "down":
        if not hotkey_chord.match(hotkey_cfg, updated, vk):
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