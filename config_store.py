# config_store.py - one owner of the settings channel in-process.
#
# The app used to re-parse settings.json on every hotkey event (plus a retry
# ladder for transient mid-replace reads); every reader was ambient. This
# module makes the settings file an internal persistence adapter: load once
# into a validated snapshot, hand out deep copies, persist through one
# replace() that reuses settings.save_settings' atomic temp+fsync+replace
# writer, and notify subscribers on change. The hook, warmup, session and GUI
# read the snapshot; the file is written only here.
import copy
import os
import threading

import settings as settings_mod
from settings import load_settings, save_settings


def _same_path(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(
        os.path.abspath(b))


class ConfigStore:
    """Validated snapshot + single save path + change subscription.

    Construct with the settings file path (optionally injecting loader/writer
    for tests); the loader runs once at construction. ``get()`` returns an
    independent deep copy, so consumers can mutate freely; ``replace()``
    validates like a file load (stale unknown keys dropped), writes atomically,
    swaps the snapshot and notifies subscribers.
    """

    def __init__(self, path, loader=None, writer=None):
        self._path = os.path.abspath(path)
        self._loader = loader or load_settings
        self._writer = writer or save_settings
        self._lock = threading.Lock()
        self._subscribers = []
        self._snapshot = self._loader(self._path)

    @property
    def path(self):
        """The absolute settings file path this store owns."""
        return self._path

    def get(self):
        """A deep copy of the validated snapshot (safe to mutate)."""
        with self._lock:
            return copy.deepcopy(self._snapshot)

    def replace(self, cfg):
        """Validate, persist atomically, swap the snapshot, notify subscribers.

        ``cfg`` is normalized exactly like a file load (defaults merged,
        stale unknown keys dropped, enums ranged-in), so the file, the
        snapshot and every subscriber always agree. A failing subscriber never
        breaks the save.
        """
        validated = settings_mod.validated_settings(cfg)
        with self._lock:
            self._writer(self._path, validated)
            self._snapshot = validated
            subscribers = list(self._subscribers)
        for fn in subscribers:
            try:
                fn(validated)
            except Exception:  # noqa: BLE001, S110 - a failing subscriber must
                pass           # never abort the settings save

    def subscribe(self, fn):
        """Register a callback: fn(validated_snapshot) after each replace."""
        with self._lock:
            if fn not in self._subscribers:
                self._subscribers.append(fn)

    def unsubscribe(self, fn):
        """Remove a previously registered subscriber callback."""
        with self._lock:
            if fn in self._subscribers:
                self._subscribers.remove(fn)


def for_path(path):
    """The store owning `path`: the process-wide one, or a fresh instance.

    The settings GUI lives on its own thread but serves the same file as the
    app; giving it back the app's store means a GUI save is instantly visible
    to the hook/warmup readers. When no store owns the path yet (standalone
    GUI run, tests) a fresh store is created for the caller.
    """
    if _process_store is not None and _same_path(_process_store.path, path):
        return _process_store
    return ConfigStore(path)


_process_lock = threading.Lock()
_process_store = None


def start(path):
    """Open the process-wide store for `path` (first call wins)."""
    global _process_store
    with _process_lock:
        if _process_store is None:
            _process_store = ConfigStore(path)
        return _process_store


def reset():
    """Drop the process-wide store (test seam: fresh default per test)."""
    global _process_store
    with _process_lock:
        _process_store = None