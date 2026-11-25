# timing.py - one dictation press's latency breakdown.
#
# The press path spans four modules (hook, controller, session, capture) and
# two threads (the keyboard hook callback and the bubble's hold timer), so the
# marks cannot be a local variable and a thread-local would lose the timer
# thread's paint mark. One process-wide "current press" is enough: the OS
# serialises low-level hook callbacks, so only one press is in flight at a
# time. Every call is a no-op with no press open, which keeps the production
# path free of guards.
import threading
import time

_lock = threading.Lock()
_current = None


class Press:
    """One press's stopwatch: marks are (name, ms since the hook saw the key)."""

    def __init__(self, vk, t0):
        self.vk = vk
        self.t0 = t0
        self._marks = []

    def mark(self, name):
        with _lock:
            self._marks.append((name, (time.perf_counter() - self.t0) * 1000.0))

    def summary(self):
        with _lock:
            body = " ".join("%s=%.1f" % (n, ms) for n, ms in self._marks)
            total = (time.perf_counter() - self.t0) * 1000.0
        return "T press vk=0x%02X %s total=%.1fms" % (self.vk, body, total)


def begin(vk, hook_in_t=None):
    """Open a press at ``hook_in_t`` (the hook's entry) and return it."""
    global _current
    with _lock:
        _current = Press(
            vk, hook_in_t if hook_in_t is not None else time.perf_counter())
        return _current


def current():
    """The press in flight, or None."""
    return _current


def mark(name):
    """Record one segment boundary; no-op without a press."""
    press = _current
    if press is not None:
        press.mark(name)


def reset():
    """Drop the press in flight (tests, and a hard stop).

    Production code closes a press with ``finish``; this exists so tests do
    not have to poke the module's globals.
    """
    global _current
    with _lock:
        _current = None


def finish(log, press=None):
    """Emit the summary once and close the press; None without a press.

    ``press`` names the record the caller means: a slow worker finishing a
    cancelled press must not close the press that replaced it.
    """
    global _current
    current = _current
    if current is None or (press is not None and press is not current):
        return None
    _current = None
    log(current.summary())
    return current
