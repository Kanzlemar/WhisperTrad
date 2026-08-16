# controller.py - the dictation control loop behind one small interface.
#
# One seam ahead of the Win32 hook: feed ``handle_event(kind, vk)``, get a
# swallow/ignore decision and the side effects (gesture press, session lock,
# busy notification). The controller owns the hotkey modifier state between
# events, the paused guard, and the bubble framing for locked mode — the state
# whispertrad.py used to scatter across module globals. Session, gesture,
# settings-getter, notify and bubble arrive as injected adapters so the loop is
# unit-testable with synthetic key events and fakes.
import hotkey_chord
import hotkey_decision


class DictationController:
    """The app's control loop: key events in, gesture/session/bubble effects out.

    Mirrors the behaviour the hook adapter used to implement directly:
    ``handle_event`` cold-reads the settings snapshot, decides via the
    hotkey_decision module, dispatches to the gesture, and swallows matched
    chords. Double-tap locked mode is ``enter_locked``.
    """

    def __init__(self, session, gesture, settings_getter,
                 notify=None, bubble=None, log=None):
        self._session = session
        self._gesture = gesture
        self._get_settings = settings_getter
        self._notify = notify or (lambda msg, **kw: None)
        self._bubble = bubble or (lambda mode, **kw: None)
        self._log = log or (lambda msg: None)
        self._hotkey_state = dict.fromkeys(hotkey_chord.FLAG_NAMES, False)
        self._paused = False

    @property
    def paused(self):
        """True while the hotkey is muted (暫停錄音)."""
        return self._paused

    def toggle_pause(self):
        """Flip the pause flag; True after the call means the hotkey is muted."""
        self._paused = not self._paused
        return self._paused

    def handle_event(self, kind, vk):
        """Feed one key event; returns True when the key must be swallowed.

        ``kind`` is "down" or "up"; ``vk`` is the Win32 virtual-key code. The
        modifier state is owned here, between events; the decision module is
        pure.
        """
        cfg = self._get_settings()
        hk = cfg["hotkey"]
        busy = self._session is not None and self._session.busy
        action, updated = hotkey_decision.decide(
            kind, vk, self._hotkey_state, hk, busy, self._paused)
        self._hotkey_state = updated
        return self._dispatch(action)

    def enter_locked(self):
        """Double-tap: drop the trial tap's audio and run a fresh locked stream."""
        self._session.discard()
        if self._session.start():
            self._bubble("locked")

    def _dispatch(self, action):
        """Apply a decision-module action to the gesture/session/bubble."""
        if action == hotkey_decision.ACTION_PRESS_DOWN:
            if self._gesture is not None:
                self._gesture.press_down()
                return True
            return False
        if action == hotkey_decision.ACTION_PRESS_UP:
            if self._gesture is not None:
                self._gesture.press_up()
            return False
        if action == hotkey_decision.ACTION_SWALLOW:
            if self._gesture is not None:
                self._notify(hotkey_decision.BUSY_NOTIFY)
                return True
            return False
        return False  # ACTION_IGNORE