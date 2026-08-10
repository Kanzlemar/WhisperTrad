# WhisperTrad settings module.
# Single source of truth for user configuration. Both the main app and the
# settings GUI cold-read this module each time they act; there is no shared
# in-memory state channel after a file save.
import copy
import json
import os
import sys

from paths import models_dir as _models_dir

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
    "delivery_mode": "paste",  # paste | type  (paste = clipboard+Ctrl+V, type = per-char Unicode keystrokes)
    "model": {
        "backend": "funasr",     # derived from preset; kept for legacy/auto
        "size": "small",         # tiny | base | small | medium (legacy whisper size)
        "device": "cuda",        # cuda | cpu
        "compute_type": "float16",
    },
    "ui": {
        "theme": "system",       # system | light | dark
        "accent": "#22D2FF",     # Windows accent / GUI accent colour
    },
}

VALID_MODEL_SIZES = ("tiny", "base", "small", "medium")
VALID_MODEL_DEVICES = ("cuda", "cpu")
VALID_MODEL_BACKENDS = ("whisper", "funasr", "auto")
DELIVERY_MODES = ("paste", "type")
LANGUAGES = ("auto", "yue", "zh-CN", "zh-TW", "en")
VALID_UI_THEMES = ("system", "light", "dark")
BRAND_ACCENT = "#22D2FF"
_HOTKEY_FLAGS = ("ctrl", "alt", "shift", "win")

DEFAULT_PRESET = "whisper-large-v2-cantonese"

# Repo-local CTranslate2 conversion directory for whisper fine-tunes.
CT2_DIR = _models_dir()

# Named model presets. `source` is either a faster-whisper size string (HF) or
# an absolute path to a local CTranslate2 checkpoint under CT2_DIR.
# `auto` is a json-only preset for legacy users: SenseVoice first, English
# routed to whisper-small. It is intentionally absent from PRESET_OPTIONS.
PRESETS = {
    "sensevoice": {"engine": "funasr", "source": None},
    "auto": {"engine": "auto", "source": None},
    "whisper-small": {"engine": "whisper", "source": "small"},
    "whisper-turbo": {"engine": "whisper", "source": "large-v3-turbo"},
    "whisper-small-cantonese": {
        "engine": "whisper",
        "source": os.path.join(CT2_DIR, "whisper-small-cantonese"),
    },
    "whisper-large-v2-cantonese": {
        "engine": "whisper",
        "source": os.path.join(CT2_DIR, "whisper-large-v2-cantonese"),
    },
}

PRESET_LABELS = {
    "sensevoice": "SenseVoiceSmall",
    "whisper-small": "Whisper small",
    "whisper-turbo": "Whisper large-v3-turbo",
    "whisper-small-cantonese": "Whisper small (Cantonese)",
    "whisper-large-v2-cantonese": "Whisper large-v2 (Cantonese)",
}

# GUI dropdown order; the json-only `auto` preset is intentionally excluded.
PRESET_OPTIONS = (
    "sensevoice",
    "whisper-small",
    "whisper-turbo",
    "whisper-small-cantonese",
    "whisper-large-v2-cantonese",
)

# Presets shipped inside the portable bundle. Everything else stays usable in
# a dev loop but is not part of the packaged artifact.
BUNDLED_PRESETS = (
    "sensevoice",
    "whisper-small-cantonese",
    "whisper-large-v2-cantonese",
)

# The bundled Cantonese fallback preset: source path + display name. Frozen
# builds route missing checkpoints to this instead of a network fetch.
_FALLBACK_PRESET = "whisper-small-cantonese"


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


def _validate(cfg, raw_model=None):
    """Sanitise a config to factory defaults when values are invalid."""
    _validate_recording(cfg)
    _validate_model(cfg, raw=raw_model)
    _validate_hotkey(cfg)
    _validate_ui(cfg)
    if cfg["language"] not in LANGUAGES:
        cfg["language"] = DEFAULTS["language"]
    if not isinstance(cfg.get("convert_to_traditional"), bool):
        cfg["convert_to_traditional"] = DEFAULTS["convert_to_traditional"]
    if cfg.get("delivery_mode") not in DELIVERY_MODES:
        cfg["delivery_mode"] = DEFAULTS["delivery_mode"]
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
    raw_model = loaded.get("model")
    if not isinstance(raw_model, dict):
        raw_model = None
    merged = _merge(DEFAULTS, loaded)
    if "converter" in merged:
        del merged["converter"]  # legacy subprocess config, removed in portable build
    return _validate(merged, raw_model=raw_model)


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


def _validate_model(cfg, raw=None):
    model = cfg.setdefault("model", {})
    preset = model.get("preset")
    if preset not in PRESETS:
        # Legacy migration: a file that predates `preset` maps an explicit
        # legacy backend to the closest named preset. A brand-new config with
        # neither `preset` nor an explicit `backend` (i.e. not present in the
        # raw JSON) gets the current DEFAULT_PRESET.
        backend = (raw or {}).get("backend")
        if backend == "funasr":
            preset = "sensevoice"
        elif backend == "auto":
            preset = "auto"
        elif backend == "whisper":
            preset = "whisper-small"
        else:
            preset = DEFAULT_PRESET
        model["preset"] = preset
    model["backend"] = _preset_backend(preset)
    if model.get("size") not in VALID_MODEL_SIZES:
        model["size"] = DEFAULTS["model"]["size"]
    if model.get("device") not in VALID_MODEL_DEVICES:
        model["device"] = DEFAULTS["model"]["device"]
    if not isinstance(model.get("compute_type"), str):
        model["compute_type"] = DEFAULTS["model"]["compute_type"]


def _preset_backend(preset):
    """Derive the legacy `backend` field from a preset name."""
    return PRESETS[preset]["engine"]


def _validate_hotkey(cfg):
    hk = cfg.setdefault("hotkey", {})
    for flag in _HOTKEY_FLAGS:
        hk[flag] = bool(hk.get(flag, False))
    try:
        hk["vk"] = int(hk.get("vk", DEFAULTS["hotkey"]["vk"]))
    except (TypeError, ValueError):
        hk["vk"] = DEFAULTS["hotkey"]["vk"]


def _validate_ui(cfg):
    ui = cfg.setdefault("ui", {})
    if ui.get("theme") not in VALID_UI_THEMES:
        ui["theme"] = DEFAULTS["ui"]["theme"]
    if not isinstance(ui.get("accent"), str) or not ui["accent"].startswith("#"):
        ui["accent"] = DEFAULTS["ui"]["accent"]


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


def delivery_mode(cfg):
    """Return the validated delivery mode ('paste' or 'type')."""
    mode = cfg.get("delivery_mode", DEFAULTS["delivery_mode"])
    if mode not in DELIVERY_MODES:
        mode = DEFAULTS["delivery_mode"]
    return mode


def ui_theme(cfg):
    """Return the validated GUI theme ('system' | 'light' | 'dark')."""
    theme = cfg.get("ui", {}).get("theme", DEFAULTS["ui"]["theme"])
    if theme not in VALID_UI_THEMES:
        theme = DEFAULTS["ui"]["theme"]
    return theme


def ui_accent(cfg):
    """Return the validated GUI accent colour ('#RRGGBB')."""
    accent = cfg.get("ui", {}).get("accent", DEFAULTS["ui"]["accent"])
    if not isinstance(accent, str) or not accent.startswith("#"):
        accent = DEFAULTS["ui"]["accent"]
    return accent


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


def preset_params(cfg):
    """Return the (engine, source, device, compute_type) tuple for the preset.

    `engine` is ``funasr`` / ``whisper`` / ``auto``; `source` is a faster-whisper
    size string, an absolute CTranslate2 path, or None for SenseVoice/auto.
    Device compute-type derivation mirrors :func:`model_params`.
    """
    model = cfg["model"]
    preset = model.get("preset", DEFAULT_PRESET)
    info = PRESETS.get(preset)
    if info is None:
        info = PRESETS[DEFAULT_PRESET]
    engine, source = info["engine"], info["source"]
    device = model["device"]
    if device == "cpu":
        compute_type = "int8"
    else:
        compute_type = model.get("compute_type", "float16")
    return engine, source, device, compute_type


def resolve_whisper_source(source):
    """A loadable faster-whisper source: a size string or an existing CT2 dir.

    A missing local CTranslate2 dir resolves to the bundled
    ``whisper-small-cantonese`` checkpoint so dictation never bricks offline;
    callers log the fallback themselves.
    """
    if isinstance(source, str) and os.path.isabs(source) and not os.path.isdir(source):
        return PRESETS[_FALLBACK_PRESET]["source"]
    return source


def bundled_fallback_source():
    """Source path of the bundled Cantonese fallback checkpoint."""
    return PRESETS[_FALLBACK_PRESET]["source"]


def bundled_preset_options(frozen=False):
    """Presets offered to the user: bundled-only when frozen, all in dev.

    Frozen builds ship only the three bundled checkpoints, so GUI/settings
    never present a preset whose weights cannot be loaded offline.
    """
    if frozen or getattr(sys, "frozen", False):
        return BUNDLED_PRESETS
    return PRESET_OPTIONS


def engine_fallback_source():
    """Whisper source used when the funasr/auto engine fails at runtime.

    Prefers the bundled Cantonese checkpoint when it is on disk (offline-safe),
    otherwise falls back to the HF ``small`` size for a dev loop.
    """
    bundled = bundled_fallback_source()
    if os.path.isdir(bundled):
        return bundled
    return "small"


def preset_label(preset):
    """Friendly display name for a preset id (falls back to the id itself)."""
    return PRESET_LABELS.get(preset, preset)


def backend_label(cfg):
    """Human-readable current-model string for the GUI (no transcriber import).

    Mirrors ``Transcriber.backend_detail`` so the settings window can show the
    active preset/device/compute type without importing model-loading code.
    """
    preset = cfg["model"].get("preset", DEFAULT_PRESET)
    engine, source, device, compute_type = preset_params(cfg)
    if engine == "funasr":
        return "SenseVoiceSmall (%s %s)" % (device, compute_type)
    if engine == "auto":
        return "Auto · SenseVoiceSmall + faster-whisper (%s %s)" % (device, compute_type)
    label = preset_label(preset)
    local = " · local" if isinstance(source, str) and os.path.isabs(source) else ""
    return "%s (%s %s%s)" % (label, device, compute_type, local)


def preset_for_source(source):
    """Preset id whose checkpoint dir equals an absolute `source` path.

    Used to label transcripts when the engine reports the resolved (absolute)
    checkpoint path rather than the preset id picked by the user.
    """
    if not isinstance(source, str) or not os.path.isabs(source):
        return None
    for pid, info in PRESETS.items():
        if info.get("source") == source:
            return pid
    return None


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