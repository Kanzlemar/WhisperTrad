# paths.py - single place for every runtime path.
#
# Both dev and packaged (PyInstaller) layouts root here. In dev the root is
# this module's directory; a frozen build roots everything in sys._MEIPASS so
# models, the wav scratch, settings.json and the log all resolve under the
# packaged _internal folder. Callers ask this module instead of deriving
# their own paths.
import os
import sys
from types import SimpleNamespace


def resolve_paths(root_dir=None, frozen=None):
    """Resolve the root and every runtime path under it.

    `root_dir` is an explicit anchor (tests). When None it defaults to
    ``sys._MEIPASS`` for a frozen build (unless ``frozen`` is forced False),
    otherwise the directory containing this module.
    """
    if root_dir is None:
        is_frozen = getattr(sys, "frozen", False) if frozen is None else bool(frozen)
        if is_frozen:
            root_dir = getattr(sys, "_MEIPASS", None) \
                or os.path.dirname(os.path.abspath(sys.executable))
        else:
            root_dir = os.path.dirname(os.path.abspath(__file__))
    return SimpleNamespace(
        root=root_dir,
        settings_file=os.path.join(root_dir, "settings.json"),
        wav_scratch=os.path.join(root_dir, "_tmp.wav"),
        log_path=os.path.join(root_dir, "app.log"),
        models_dir=os.path.join(root_dir, ".models"),
    )


def root():
    return resolve_paths().root


def settings_file():
    return resolve_paths().settings_file


def wav_scratch():
    return resolve_paths().wav_scratch


def log_path():
    return resolve_paths().log_path


def models_dir():
    return resolve_paths().models_dir