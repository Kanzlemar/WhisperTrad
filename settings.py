# WhisperTrad settings module.
# Single source of truth for user configuration. Both the main app and the
# settings GUI cold-read this module each time they act; there is no shared
# in-memory state channel after a file save.
#
# Ownership split: this module owns the config shape + validation and the
# 已安裝模型 registry *reads* (``installed_models`` / ``installed_entry`` /
# ``is_installed``); model_resolution owns "which model runs" (preset/installed
# id -> engine, source, label -> see its one-id MODEL_DEFS table); model_manager
# owns registry mutations, catalog + search, install/uninstall lifecycle.
# Consumers never go around these seams for reads.
import copy
import json
import os
import tempfile

import hotkey_chord
import model_resolution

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
        "compute_type": "auto",  # auto -> int8_float16 if GPU supports it, else fallback
        "installed": [],         # 已安裝模型 registry (see INSTALLED_PREFIX)
        "initial_prompt": "",    # optional Whisper prompt (e.g. mixed yue+en terms)
        "hotwords": "",          # optional faster-whisper hotword hints
    },
    "ui": {
        "theme": "system",       # system | light | dark
        "accent": "#22D2FF",     # Windows accent / GUI accent colour
    },
    "general": {
        "start_at_login": False,  # 開機自啟動 intent; the Run key is the applied state
        # 首次啟動新手導覽完成旗標；獨立儲存，唔從 model.installed 推斷
        "onboarding_completed": False,
    },
}

VALID_MODEL_SIZES = ("tiny", "base", "small", "medium")
VALID_MODEL_DEVICES = ("cuda", "cpu")
VALID_MODEL_BACKENDS = ("whisper", "funasr", "auto")
DELIVERY_MODES = ("paste", "type")
LANGUAGES = ("auto", "yue", "zh-CN", "zh-TW", "en")
VALID_UI_THEMES = ("system", "light", "dark")
BRAND_ACCENT = "#22D2FF"

INSTALLED_PREFIX = model_resolution.INSTALLED_PREFIX
DEFAULT_PRESET = model_resolution.DEFAULT_PRESET


def settings_path(directory, flag="settings"):
    """Location of the settings file for a flag under `directory`."""
    return os.path.join(directory, flag + ".json")


def start_at_login(cfg):
    """The validated 開機自啟動 intent (settings.json is the source of truth)."""
    general = cfg.get("general") if isinstance(cfg, dict) else None
    value = general.get("start_at_login") if isinstance(general, dict) else None
    if not isinstance(value, bool):
        value = DEFAULTS["general"]["start_at_login"]
    return value


def onboarding_completed(cfg):
    """The validated 首次啟動新手導覽完成旗標 (never inferred from installed models)."""
    general = cfg.get("general") if isinstance(cfg, dict) else None
    value = general.get("onboarding_completed") if isinstance(general, dict) else None
    if not isinstance(value, bool):
        value = DEFAULTS["general"]["onboarding_completed"]
    return value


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
    """Sanitise a config to factory defaults when values are invalid.

    Unknown top-level keys (e.g. the legacy ``output_mode``) are dropped so a
    misspelled or stale key cannot ship in silence forever.
    """
    for key in [k for k in cfg if k not in DEFAULTS]:
        del cfg[key]
    _validate_recording(cfg)
    _validate_model(cfg, raw=raw_model)
    _validate_hotkey(cfg)
    _validate_ui(cfg)
    _validate_general(cfg)
    if cfg["language"] not in LANGUAGES:
        cfg["language"] = DEFAULTS["language"]
    if not isinstance(cfg.get("convert_to_traditional"), bool):
        cfg["convert_to_traditional"] = DEFAULTS["convert_to_traditional"]
    if cfg.get("delivery_mode") not in DELIVERY_MODES:
        cfg["delivery_mode"] = DEFAULTS["delivery_mode"]
    return cfg


def validated_settings(cfg):
    """Validate an in-memory config exactly like a file load does.

    The config-store module uses this to normalize a snapshot before
    persisting; ``load_settings`` is this function over a file read.
    """
    if not isinstance(cfg, dict):
        cfg = {}
    raw_model = cfg.get("model")
    if not isinstance(raw_model, dict):
        raw_model = None
    merged = _merge(DEFAULTS, cfg)
    return _validate(merged, raw_model=raw_model)


def load_settings(cfg_path):
    """Load settings from a JSON file, merged over defaults, validated."""
    loaded = {}
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            loaded = json.load(f)
    except FileNotFoundError:
        loaded = {}   # absent file = factory defaults, no retry cost
    except (OSError, ValueError):
        # A cold reader can transiently hit a file that is mid-replace
        # (Windows renames over an open file in two phases) and must never
        # fall back to defaults for a keystroke that landed in that window;
        # retry briefly before treating the file as genuinely bad.
        import time
        deadline = time.time() + 0.2
        while True:
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                break
            except FileNotFoundError:
                loaded = {}
                break
            except (OSError, ValueError):
                if time.time() >= deadline:
                    break
                time.sleep(0.001)
    return validated_settings(loaded)


def save_settings(cfg_path, cfg):
    """Persist the full settings dict to a JSON file at cfg_path.

    Atomic: the config is written to a temp file in the same directory,
    flushed and fsynced, then moved over the target with ``os.replace`` — so
    a cold reader (the hook cold-reads this file on every keydown) can only
    ever see the complete old or the complete new configuration, never a
    partially-written one. A failure between write and replace leaves the old
    settings.json fully intact; the temp file is removed on failure.

    Windows quirk: a reader that happens to hold the file open blocks the
    rename with a transient ``PermissionError`` (no FILE_SHARE_DELETE on a
    plain ``open``), so the replace is retried briefly before giving up.
    """
    import time
    directory = os.path.dirname(os.path.abspath(cfg_path))
    fd, tmp_path = tempfile.mkstemp(
        prefix=os.path.basename(cfg_path) + ".", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        deadline = time.time() + 0.5
        while True:
            try:
                os.replace(tmp_path, cfg_path)
                break
            except PermissionError:
                if time.time() >= deadline:
                    raise
                time.sleep(0.001)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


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
    if preset is None or (preset not in model_resolution.PRESET_IDS
                          and not preset.startswith(INSTALLED_PREFIX)):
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
    installed = model.setdefault("installed", [])
    if not isinstance(installed, list):
        model["installed"] = []
    else:
        model["installed"] = [e for e in installed if _valid_installed(e)]
    model["backend"] = _preset_backend(preset, cfg)
    if model.get("size") not in VALID_MODEL_SIZES:
        model["size"] = DEFAULTS["model"]["size"]
    if model.get("device") not in VALID_MODEL_DEVICES:
        model["device"] = DEFAULTS["model"]["device"]
    if not isinstance(model.get("compute_type"), str):
        model["compute_type"] = DEFAULTS["model"]["compute_type"]
    if not isinstance(model.get("initial_prompt"), str):
        model["initial_prompt"] = DEFAULTS["model"]["initial_prompt"]
    if not isinstance(model.get("hotwords"), str):
        model["hotwords"] = DEFAULTS["model"]["hotwords"]


def _valid_installed(entry):
    """An installed entry must carry the registry's minimum shape."""
    if not isinstance(entry, dict):
        return False
    if not isinstance(entry.get("id"), str) or not entry["id"]:
        return False
    if entry.get("engine") not in ("whisper", "funasr"):
        return False
    if not isinstance(entry.get("repo"), str):
        return False
    if not isinstance(entry.get("source_dir"), str):
        return False
    return True


def installed_models(cfg):
    """The validated 已安裝模型 registry list."""
    model = cfg.get("model") if isinstance(cfg, dict) else None
    if not isinstance(model, dict) or not isinstance(model.get("installed"), list):
        return []
    return [e for e in model["installed"] if _valid_installed(e)]


def installed_entry(cfg, model_id):
    """Registry entry by id, or None."""
    for entry in installed_models(cfg):
        if entry["id"] == model_id:
            return entry
    return None


def is_installed(cfg, model_id):
    """True when a model id is present in the 已安裝模型 registry."""
    return installed_entry(cfg, model_id) is not None


def _preset_backend(preset, cfg=None):
    """Derive the legacy `backend` field from a preset name.

    ``installed:`` presets resolve through the 已安裝模型 registry; unknown
    presets keep the default backend. Delegates to model_resolution's one
    engine table.
    """
    engine = model_resolution.engine_of(preset, cfg)
    return engine if engine else DEFAULTS["model"]["backend"]


def _validate_hotkey(cfg):
    hk = cfg.setdefault("hotkey", {})
    for flag in hotkey_chord.FLAG_NAMES:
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


def _validate_general(cfg):
    general = cfg.setdefault("general", {})
    if not isinstance(general.get("start_at_login"), bool):
        general["start_at_login"] = DEFAULTS["general"]["start_at_login"]
    if not isinstance(general.get("onboarding_completed"), bool):
        general["onboarding_completed"] = DEFAULTS["general"][
            "onboarding_completed"]


def get_settings(cfg_path):
    """Load and return the validated settings for path."""
    return load_settings(cfg_path)


import converter


def should_convert(cfg, language):
    """Whether transcribed text for `language` should pass through the trad converter.

    Delegates to converter.should_convert (single owner of text shaping policy).
    """
    return converter.should_convert(cfg, language)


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


def recording_params(cfg):
    """Return the (device, sample_rate) pair for the recorder."""
    return cfg["recording"]["device"], cfg["recording"]["sample_rate"]


def hotkey_match(hotkey_cfg, pressed, vk):
    """True when every configured modifier is held and none extra, and `vk` matches.

    Thin delegate onto the hotkey_chord module, which owns the chord facts.
    """
    return hotkey_chord.match(hotkey_cfg, pressed, vk)
