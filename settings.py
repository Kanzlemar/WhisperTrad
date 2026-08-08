# WhisperTrad settings module.
# Single source of truth for user configuration. Both the main app and the
# settings GUI cold-read this module each time they act; there is no shared
# in-memory state channel after a file save.
import copy
import json
import os

DEFAULTS = {
    "recording": {
        "device": "default",
        "sample_rate": 16000,
    },
    "hotkey": {
        "ctrl": True,
        "alt": False,
        "shift": False,
        "win": True,
        "vk": 0x5B,  # VK_LWIN
    },
    "language": "auto",        # auto | yue | zh-CN | zh-TW | en ...
    "convert_to_traditional": True,
    "model": {
        "backend": "whisper",  # whisper (faster-whisper) | funasr (SenseVoiceSmall)
        "size": "small",       # tiny | base | small | medium
        "device": "cuda",      # cuda | cpu
        "compute_type": "float16",
    },
    "converter": {
        "python_exe": r"C:\Users\kevin\AppData\Local\Programs\Python\Python310\python.exe",
        "script": "converter.py",
    },
}

VALID_MODEL_SIZES = ("tiny", "base", "small", "medium")
VALID_MODEL_DEVICES = ("cuda", "cpu")
VALID_MODEL_BACKENDS = ("whisper", "funasr", "auto")
LANGUAGES = ("auto", "yue", "zh-CN", "zh-TW", "en")
_HOTKEY_FLAGS = ("ctrl", "alt", "shift", "win")


def settings_path(directory, flag="settings"):
    """Location of the settings file for a flag under `directory`."""
    return os.path.join(directory, flag + ".json")


def _merge(base, overrides):
    """Recursively merge overrides into a base dict, keeping unknown keys."""
    result = copy.deepcopy(base)
    if not isinstance(overrides, dict):
        return result
    for k, v in overrides.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _merge(result[k], v)
        else:
            result[k] = copy.deepcopy(v)
    return result


def _validate(cfg):
    """Sanitise a config to factory defaults when values are invalid."""
    _validate_recording(cfg)
    _validate_model(cfg)
    _validate_hotkey(cfg)
    if cfg["language"] not in LANGUAGES:
        cfg["language"] = DEFAULTS["language"]
    if not isinstance(cfg.get("convert_to_traditional"), bool):
        cfg["convert_to_traditional"] = DEFAULTS["convert_to_traditional"]
    return cfg


def load_settings(cfg_path):
    """Load settings from a JSON file, merged over defaults, validated."""
    loaded = {}
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            loaded = json.load(f)
    except (OSError, ValueError):
        loaded = {}
    if not isinstance(loaded, dict):
        loaded = {}
    merged = _merge(DEFAULTS, loaded)
    return _validate(merged)


def save_settings(cfg_path, cfg):
    """Persist the full settings dict to a JSON file at cfg_path."""
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def _validate_recording(cfg):
    rec = cfg.setdefault("recording", {})
    rate = rec.get("sample_rate", DEFAULTS["recording"]["sample_rate"])
    try:
        rec["sample_rate"] = int(rate)
    except (TypeError, ValueError):
        rec["sample_rate"] = DEFAULTS["recording"]["sample_rate"]
    if not isinstance(rec.get("device", ""), str) or not rec["device"]:
        rec["device"] = DEFAULTS["recording"]["device"]


def _validate_model(cfg):
    model = cfg.setdefault("model", {})
    if model.get("backend") not in VALID_MODEL_BACKENDS:
        model["backend"] = DEFAULTS["model"]["backend"]
    if model.get("size") not in VALID_MODEL_SIZES:
        model["size"] = DEFAULTS["model"]["size"]
    if model.get("device") not in VALID_MODEL_DEVICES:
        model["device"] = DEFAULTS["model"]["device"]
    if not isinstance(model.get("compute_type"), str):
        model["compute_type"] = DEFAULTS["model"]["compute_type"]


def _validate_hotkey(cfg):
    hk = cfg.setdefault("hotkey", {})
    for flag in _HOTKEY_FLAGS:
        hk[flag] = bool(hk.get(flag, False))
    try:
        hk["vk"] = int(hk.get("vk", DEFAULTS["hotkey"]["vk"]))
    except (TypeError, ValueError):
        hk["vk"] = DEFAULTS["hotkey"]["vk"]


def get_settings(cfg_path):
    """Load and return the validated settings for path."""
    return load_settings(cfg_path)


def should_convert(cfg, language):
    """Whether transcribed text for `language` should pass through the trad converter."""
    if not cfg["convert_to_traditional"]:
        return False
    if not bool(language):
        return False
    return language.startswith("zh") or language.startswith("yue")


def model_params(cfg):
    """Return the (size, device, compute_type) triple for the transcriber.

    Compute type is derived: float16 on CUDA, int8 on CPU.
    """
    model = cfg["model"]
    size, device = model["size"], model["device"]
    if device == "cpu":
        compute_type = "int8"
    else:
        compute_type = model.get("compute_type", "float16")
    return size, device, compute_type


def recording_params(cfg):
    """Return the (device, sample_rate) pair for the recorder."""
    return cfg["recording"]["device"], cfg["recording"]["sample_rate"]


def hotkey_match(hotkey_cfg, pressed, vk):
    """True when every configured modifier is held and none extra, and `vk` matches."""
    if hotkey_cfg["vk"] is not None and vk != hotkey_cfg["vk"]:
        return False
    expected = {flag: bool(hotkey_cfg.get(flag, False)) for flag in _HOTKEY_FLAGS}
    for flag in _HOTKEY_FLAGS:
        if bool(pressed.get(flag, False)) != expected[flag]:
            return False
    return True