# WhisperTrad settings module.
# Single source of truth for user configuration. Both the main app and the
# settings GUI cold-read this module each time they act; there is no shared
# in-memory state channel after a file save.
#
# Ownership split with model_manager: this module owns the config shape +
# validation, the 已安裝模型 registry *reads* (``installed_models`` /
# ``installed_entry`` / ``installed_for_source`` / ``is_installed``) and preset
# resolution; model_manager owns registry mutations, catalog + search,
# install/uninstall lifecycle. Consumers never go around this seam for reads.
import copy
import json
import os
import sys
import tempfile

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
        "installed": [],         # 已安裝模型 registry (see INSTALLED_PREFIX)
    },
    "ui": {
        "theme": "system",       # system | light | dark
        "accent": "#22D2FF",     # Windows accent / GUI accent colour
    },
    "general": {
        "start_at_login": False,  # 開機自啟動 intent; the Run key is the applied state
    },
}

VALID_MODEL_SIZES = ("tiny", "base", "small", "medium")
VALID_MODEL_DEVICES = ("cuda", "cpu")
VALID_MODEL_BACKENDS = ("whisper", "funasr", "auto")
INSTALLED_PREFIX = "installed:"   # preset ids for 已安裝模型 registry entries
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
    "whisper-large-v3": {
        "engine": "whisper",
        "source": os.path.join(CT2_DIR, "whisper-large-v3"),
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
    "whisper-large-v3": "Whisper large-v3",
}

# GUI dropdown order; the json-only `auto` preset is intentionally excluded.
PRESET_OPTIONS = (
    "sensevoice",
    "whisper-small",
    "whisper-turbo",
    "whisper-small-cantonese",
    "whisper-large-v2-cantonese",
    "whisper-large-v3",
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


def start_at_login(cfg):
    """The validated 開機自啟動 intent (settings.json is the source of truth)."""
    general = cfg.get("general") if isinstance(cfg, dict) else None
    value = general.get("start_at_login") if isinstance(general, dict) else None
    if not isinstance(value, bool):
        value = DEFAULTS["general"]["start_at_login"]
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
    """Sanitise a config to factory defaults when values are invalid."""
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
    if preset is None or (preset not in PRESETS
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


def installed_for_source(cfg, source):
    """Registry entry whose source_dir equals an absolute `source` path."""
    if not isinstance(source, str) or not os.path.isabs(source):
        return None
    for entry in installed_models(cfg):
        if entry.get("source_dir") == source:
            return entry
    return None


def installed_preset_options(cfg):
    """Preset ids for installed-but-not-builtin (= downloadable) models.

    Bundled preset ids are excluded: a re-downloaded bundled model resolves
    through the registry first (see :func:`preset_params`), so it must not
    appear a second time under its ``installed:`` id.
    """
    bundled_ids = set(PRESET_OPTIONS) | set(BUNDLED_PRESETS)
    return [INSTALLED_PREFIX + e["id"] for e in installed_models(cfg)
            if not e.get("builtin") and e["id"] not in bundled_ids]


def preset_options_for(cfg, frozen=None):
    """Model-page dropdown options: bundled presets + installed models.

    Adopted builtins already appear under their bundled preset id, so only
    non-builtin installed models add an ``installed:`` option.
    """
    opts = list(bundled_preset_options(frozen))
    opts.extend(installed_preset_options(cfg))
    return tuple(opts)


def _preset_backend(preset, cfg=None):
    """Derive the legacy `backend` field from a preset name.

    An ``installed:`` preset resolves through the 已安裝模型 registry.
    """
    if isinstance(preset, str) and preset.startswith(INSTALLED_PREFIX):
        entry = installed_entry(cfg, preset[len(INSTALLED_PREFIX):]) if cfg else None
        if entry:
            return entry["engine"]
        return DEFAULTS["model"]["backend"]
    return PRESETS[preset]["engine"] if preset in PRESETS else DEFAULTS["model"]["backend"]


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


def _validate_general(cfg):
    general = cfg.setdefault("general", {})
    if not isinstance(general.get("start_at_login"), bool):
        general["start_at_login"] = DEFAULTS["general"]["start_at_login"]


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
    if preset.startswith(INSTALLED_PREFIX):
        entry = installed_entry(cfg, preset[len(INSTALLED_PREFIX):])
        if entry is not None:
            engine, source = entry["engine"], entry["source_dir"]
        else:
            engine, source = PRESETS[DEFAULT_PRESET]["engine"], \
                PRESETS[DEFAULT_PRESET]["source"]
    else:
        info = PRESETS.get(preset)
        if info is None:
            info = PRESETS[DEFAULT_PRESET]
        engine, source = info["engine"], info["source"]
        # A reinstalled bundled model lives in the registry (writable dir);
        # prefer its checkpoint when present.
        entry = installed_entry(cfg, preset)
        if entry is not None and os.path.isdir(entry.get("source_dir") or ""):
            engine, source = entry["engine"], entry["source_dir"]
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


def preset_label(preset, cfg=None):
    """Friendly display name for a preset id (falls back to the id itself)."""
    if isinstance(preset, str) and preset.startswith(INSTALLED_PREFIX):
        entry = installed_entry(cfg, preset[len(INSTALLED_PREFIX):]) if cfg else None
        if entry and entry.get("label"):
            return entry["label"]
        return preset[len(INSTALLED_PREFIX):]
    return PRESET_LABELS.get(preset, preset)


def backend_label(cfg):
    """Human-readable current-model string (the one owner of this label).

    Tray, warmup log, ready notification and the settings window all read this
    string; the transcriber keeps only its per-transcript result attribution.
    """
    preset = cfg["model"].get("preset", DEFAULT_PRESET)
    engine, source, device, compute_type = preset_params(cfg)
    if engine == "funasr":
        return "SenseVoiceSmall (%s %s)" % (device, compute_type)
    if engine == "auto":
        return "Auto · SenseVoiceSmall + faster-whisper (%s %s)" % (device, compute_type)
    label = preset_label(preset, cfg)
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