# paths.py - single place for every runtime path.
#
# Both dev and packaged (PyInstaller) layouts root here. A frozen build has
# two roots: an immutable bundle root (sys._MEIPASS -> bundled models) and a
# writable user root next to the executable (settings.json, app.log, the wav
# scratch). In dev both roots are this module's directory, unless
# WHISPERTRAD_USER_ROOT redirects user-writable files to another folder.
# Callers ask this module instead of deriving their own paths.
import os
import sys
from types import SimpleNamespace


def resolve_paths(root_dir=None, frozen=None):
    """Resolve the two roots and every runtime path under them.

    A frozen build has two roots: ``root`` is the bundle root
    (``sys._MEIPASS``), holding immutable program data (bundled models,
    settings_gui.py); ``user_root`` is the folder next to the executable,
    where user-writable files (settings.json, app.log, the wav scratch) live.
    In development both roots are the directory containing this module,
    unless ``WHISPERTRAD_USER_ROOT`` points the writable root elsewhere
    (the Slim launcher layout: source in ``app/``, user data outside it).

    `root_dir` is an explicit anchor (tests); it pins both roots to the same
    value. When None the roots default by ``sys.frozen`` (unless ``frozen``
    is forced). Frozen builds and explicit ``root_dir`` ignore the env var.
    """
    is_frozen = bool(frozen if frozen is not None
                     else getattr(sys, "frozen", False))
    if root_dir is None:
        if is_frozen:
            exe_dir = os.path.dirname(os.path.abspath(sys.executable))
            root_dir = getattr(sys, "_MEIPASS", None) or exe_dir
            user_root = exe_dir
        else:
            root_dir = os.path.dirname(os.path.abspath(__file__))
            env_user_root = os.environ.get(
                "WHISPERTRAD_USER_ROOT", "").strip()
            user_root = (os.path.abspath(env_user_root)
                         if env_user_root else root_dir)
    else:
        user_root = root_dir
    return SimpleNamespace(
        root=root_dir,
        user_root=user_root,
        settings_file=os.path.join(user_root, "settings.json"),
        wav_scratch=os.path.join(user_root, "_tmp.wav"),
        log_path=os.path.join(user_root, "app.log"),
        build_stamp_file=os.path.join(user_root, "build.json"),
        app_icon_file=os.path.join(root_dir, "assets", "whispertrad.ico"),
        models_dir=os.path.join(root_dir, "model" if is_frozen else ".models"),
        user_models_dir=os.path.join(
            user_root,
            "models" if is_frozen or user_root != root_dir else ".models"),
    )


def root():
    return resolve_paths().root


def settings_file():
    return resolve_paths().settings_file


def wav_scratch():
    return resolve_paths().wav_scratch


def log_path():
    return resolve_paths().log_path


def build_stamp_file():
    """The build fingerprint JSON at the writable user root (beside the exe).

    Written by the packaging script; dev runs have none (the banner then
    says it's a dev run).
    """
    return resolve_paths().build_stamp_file


def app_icon_file():
    """The bundled multi-size Windows ``.ico`` at the immutable bundle root."""
    return resolve_paths().app_icon_file


def models_dir():
    return resolve_paths().models_dir


def user_models_dir():
    """Writable directory for user-installed model checkpoints.

    Dev: the source `.models` dir. Frozen: a `models` folder next to the exe
    (the bundle root under `_internal` is immutable install data). When
    WHISPERTRAD_USER_ROOT splits user_root from root, a `models` folder under
    user_root.
    """
    return resolve_paths().user_models_dir
