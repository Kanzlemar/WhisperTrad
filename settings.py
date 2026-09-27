# WhisperTrad settings module.
# Single source of truth for user configuration. Both the main app and the
# settings GUI cold-read this module each time they act; there is no shared
# in-memory state channel after a file save.
#
# Ownership split: this module owns the config shape + validation and the
# 已安裝模型 registry *reads* (``installed_models`` / ``installed_entry`` /
# ``installed_for_source`` / ``is_installed``); model_resolution owns "which
# model runs" (preset/installed id → engine, source, label — see its one-id
# MODEL_DEFS table); model_manager owns registry mutations, catalog + search,
# install/uninstall lifecycle. Consumers never go around these seams for
# reads.
import copy
import json
import os
import tempfile
from collections.abc import Mapping

import hotkey_chord
import model_resolution
import paths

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
DELIVERY_MODES = ("paste", "type")
LANGUAGES = ("auto", "yue", "zh-CN", "zh-TW", "en")
VALID_UI_THEMES = ("system", "light", "dark")
BRAND_ACCENT = "#22D2FF"

# Resolution facts live in model_resolution's one id table; the names below
# are re-exported because load-bearing callers (GUI/tools/tests) import them
# from settings.
INSTALLED_PREFIX = model_resolution.INSTALLED_PREFIX  # preset ids for 已安裝模型 registry entries
DEFAULT_PRESET = model_resolution.DEFAULT_PRESET
PRESET_OPTIONS = model_resolution.PRESET_OPTIONS
BUNDLED_PRESETS = model_resolution.BUNDLED_IDS


def ct2_dir():
    """Repo-local CTranslate2 conversion directory (resolved at use-time).

    An alias for :func:`paths.models_dir` kept for callers that predate
    model_resolution; resolution itself resolves through ``paths`` via
    :func:`model_resolution.preset_source`.
    """
    return paths.models_dir()


class _PresetTable(Mapping):
    """The named presets, a use-time view over model_resolution's one table.

    ``engine``/``label``/``source`` all come from ``MODEL_DEFS``; CT2
    checkpoint sources resolve per access, so a changed layout (or a
    monkeypatched ``paths``) needs no re-import.
    """

    def __getitem__(self, preset):
        if preset not in model_resolution.PRESET_IDS:
            raise KeyError(preset)
        return {"engine": model_resolution.engine_of(preset),
                "source": model_resolution.preset_source(preset)}

    def __iter__(self):
        return iter(model_resolution.PRESET_IDS)

    def __len__(self):
        return len(model_resolution.PRESET_IDS)


# The preset Mapping consumed by tools/tests/GUI; a view, not a second table.
PRESETS = _PresetTable()

PRESET_LABELS = {pid: model_resolution.MODEL_DEFS[pid]["label"]
                 for pid in PRESET_OPTIONS}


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


def has_local_model(cfg):
    """True when at least one usable local checkpoint exists for this config.

    A downloaded registry entry whose checkpoint dir is still on disk counts;
    so does an HF-size preset (faster-whisper fetches it on demand). An empty
    install with nothing usable is the fresh no-bundled-models state the
    warmup/startup notice redirects to 模型管理.
    """
    model = cfg.get("model") if isinstance(cfg, dict) else None
    preset = (model or {}).get("preset", model_resolution.DEFAULT_PRESET)
    engine, source = model_resolution.resolve(cfg, preset)
    if engine == "funasr":
        if isinstance(source, str) and source and os.path.isdir(source):
            return True
        # sensevoice with no local snapshot: funasr would fetch from the
        # network at first use — usable, but not a local checkpoint.
        return False
    if engine == "whisper":
        if isinstance(source, str) and os.path.isabs(source):
            return os.path.isdir(source)
        return True  # an HF size string loads on demand
    if engine == "auto":
        # auto warms SenseVoice first and only routes English to whisper; with
        # no local SenseVoice snapshot there is nothing to serve, so it must
        # not claim a local model (the whisper leg would silently fetch
        # `small` from the Hub instead).
        return any(os.path.isdir(e.get("source_dir") or "")
                   for e in installed_models(cfg))
    return False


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
    return model_resolution.installed_preset_options(cfg)


def preset_options_for(cfg, frozen=None):
    """Model-page dropdown options: bundled presets + installed models.

    Adopted builtins already appear under their bundled preset id, so only
    non-builtin installed models add an ``installed:`` option.
    """
    return model_resolution.preset_options_for(cfg, frozen)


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
    Engine/source resolution delegates to :mod:`model_resolution`; the
    device/compute derivation mirrors :func:`model_params`.
    """
    engine, source = model_resolution.resolve(cfg)
    device, compute_type = model_resolution.device_compute(cfg)
    return engine, source, device, compute_type


def resolve_whisper_source(source):
    """A loadable faster-whisper source: a size string or an existing CT2 dir.

    A missing local CTranslate2 dir resolves to the bundled
    ``whisper-small-cantonese`` checkpoint (offline-safe); callers log the
    fallback themselves. Thin delegate onto model_resolution.
    """
    return model_resolution.resolve_whisper_source(source)


def bundled_fallback_source():
    """Source path of the bundled Cantonese fallback checkpoint."""
    return model_resolution.bundled_fallback_source()


def bundled_preset_options(frozen=False):
    """Presets offered to the user: bundled-only when frozen, all in dev.

    Frozen builds ship only the three bundled checkpoints, so GUI/settings
    never present a preset whose weights cannot be loaded offline.
    """
    return model_resolution.bundled_preset_options(frozen)


def engine_fallback_source():
    """Whisper source used when the funasr/auto engine fails at runtime.

    Prefers the bundled Cantonese checkpoint when it is on disk (offline-safe),
    otherwise falls back to the HF ``small`` size for a dev loop.
    """
    return model_resolution.engine_fallback_source()


def preset_label(preset, cfg=None):
    """Friendly display name for a preset id (falls back to the id itself)."""
    return model_resolution.label_of(preset, cfg)


def backend_label(cfg):
    """Human-readable current-model string (the one owner of this label).

    Tray, warmup log, ready notification and the settings window all read this
    string; the transcriber keeps only its per-transcript result attribution.
    """
    return model_resolution.backend_label(cfg)


def preset_for_source(source):
    """Preset id whose checkpoint dir equals an absolute `source` path.

    Used to label transcripts when the engine reports the resolved (absolute)
    checkpoint path rather than the preset id picked by the user.
    """
    return model_resolution.preset_for_source(source)


def recording_params(cfg):
    """Return the (device, sample_rate) pair for the recorder."""
    return cfg["recording"]["device"], cfg["recording"]["sample_rate"]


def hotkey_match(hotkey_cfg, pressed, vk):
    """True when every configured modifier is held and none extra, and `vk` matches.

    Thin delegate onto the hotkey_chord module, which owns the chord facts.
    """
    return hotkey_chord.match(hotkey_cfg, pressed, vk)