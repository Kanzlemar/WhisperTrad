# model_resolution.py - the one owner of "which model runs".
#
# Resolves a preset or installed id to (engine, source, label) for the whole
# app: warmup, tray, the transcriber's routing and the Settings GUI all consume
# this module's facts. MODEL_DEFS is the single id table — model_manager's
# catalog rows and settings' preset table are views over it, so an id's engine
# and label never re-encode in a second table.
#
# Registry storage/validation and install/uninstall lifecycle stay in
# settings/model_manager per ADR-0004; this module only *reads* the validated
# snapshot's ``model.installed`` list to resolve ``installed:`` ids. settings
# delegates here, so the import dependency points one way (no settings import).
import os
import sys
from collections.abc import Mapping

import paths

INSTALLED_PREFIX = "installed:"        # preset ids for 已安裝模型 registry entries
DEFAULT_PRESET = "sensevoice"

# GUI dropdown order; the json-only `auto` preset is intentionally excluded.
PRESET_OPTIONS = (
    "sensevoice",
    "whisper-small",
    "whisper-turbo",
    "whisper-small-cantonese",
    "whisper-large-v2-cantonese",
    "whisper-large-v3",
)

# Every resolvable preset id, `auto` kept for legacy json configs only.
PRESET_IDS = PRESET_OPTIONS + ("auto",)

# Presets shipped inside the portable bundle. The bundle carries NO model
# checkpoints (users install via Settings → 模型管理), so this is empty;
# kept as the frozen-dropdown legacy hook in case a build ever re-ships
# pre-seeded models.
BUNDLED_IDS = ()

# The whisper fallback preset used when the active CT2 checkpoint is missing.
# With no bundled models, the last-resort offline ladder is the HF `small`
# size string (a dev-loop behaviour); the frozen app surfaces a "download a
# model" notice instead of a silent network fetch.
_FALLBACK_PRESET = "whisper-small-cantonese"


def _local_source(leaf):
    """Source factory for a CTranslate2 checkpoint under the local models dir."""
    return lambda: os.path.join(paths.models_dir(), leaf)


# The one id table: engine + display label (+ source) for every preset and
# catalog id. `source` is a faster-whisper size string (HF), None (funasr /
# auto / catalog-only ids), or a use-time factory for a local checkpoint —
# resolve through :func:`preset_source`. Catalog-only ids (whisper-tiny/base/
# medium/large-v3-turbo) carry engine facts so the catalog never re-encodes
# them; they are installable but not presets.
MODEL_DEFS = {
    "sensevoice": {"engine": "funasr", "label": "SenseVoiceSmall", "source": None},
    "auto": {"engine": "auto", "label": "auto", "source": None},
    "whisper-small": {"engine": "whisper", "label": "Whisper small",
                      "source": "small"},
    "whisper-turbo": {"engine": "whisper", "label": "Whisper large-v3-turbo",
                      "source": "large-v3-turbo"},
    "whisper-small-cantonese": {"engine": "whisper",
                                "label": "Whisper small (Cantonese)",
                                "source": _local_source("whisper-small-cantonese")},
    "whisper-large-v3": {"engine": "whisper", "label": "Whisper large-v3",
                         "source": _local_source("whisper-large-v3")},
    "whisper-large-v2-cantonese": {"engine": "whisper",
                                   "label": "Whisper large-v2 (Cantonese)",
                                   "source": _local_source(
                                       "whisper-large-v2-cantonese")},
    "whisper-tiny": {"engine": "whisper", "label": "Whisper tiny", "source": None},
    "whisper-base": {"engine": "whisper", "label": "Whisper base", "source": None},
    "whisper-medium": {"engine": "whisper", "label": "Whisper medium",
                       "source": None},
    "whisper-large-v3-turbo": {"engine": "whisper",
                               "label": "Whisper large-v3-turbo", "source": None},
}


class _PresetTable(Mapping):
    """The named presets, a use-time view over MODEL_DEFS.

    `engine`/`label`/`source` all come from MODEL_DEFS; CT2 checkpoint sources
    resolve per access, so a changed layout (or a monkeypatched paths) needs
    no re-import.
    """

    def __getitem__(self, preset):
        if preset not in PRESET_IDS:
            raise KeyError(preset)
        return {"engine": engine_of(preset),
                "source": preset_source(preset)}

    def __iter__(self):
        return iter(PRESET_IDS)

    def __len__(self):
        return len(PRESET_IDS)


# The preset Mapping consumed by tools/tests/GUI; a view, not a second table.
PRESETS = _PresetTable()

PRESET_LABELS = {pid: MODEL_DEFS[pid]["label"] for pid in PRESET_OPTIONS}


def preset_source(pid):
    """Resolved source for a preset id (None for funasr/auto/catalog-only)."""
    info = MODEL_DEFS.get(pid)
    if info is None:
        return None
    source = info["source"]
    return source() if callable(source) else source


def engine_of(preset, cfg=None):
    """Engine family for a preset or installed id; None when unknown."""
    if isinstance(preset, str) and preset.startswith(INSTALLED_PREFIX):
        entry = _installed_entry(cfg, preset[len(INSTALLED_PREFIX):]) if cfg else None
        if entry is not None:
            return entry.get("engine")
        return None
    info = MODEL_DEFS.get(preset) if isinstance(preset, str) else None
    return info["engine"] if info else None


# ---- registry reads (over the validated snapshot's installed list) ----

def _installed(cfg):
    model = cfg.get("model") if isinstance(cfg, dict) else None
    if not isinstance(model, dict) or not isinstance(model.get("installed"), list):
        return []
    return [e for e in model["installed"] if isinstance(e, dict)]


def _installed_entry(cfg, model_id):
    for entry in _installed(cfg):
        if entry.get("id") == model_id:
            return entry
    return None


# ---- resolution ----

def resolve(cfg, preset=None):
    """(engine, source) for the active preset, rules preserved from settings.

    ``installed:<id>`` reads the 已安裝模型 registry; a vacant entry falls back
    to DEFAULT_PRESET so dictation never bricks. A bundled preset whose id also
    has a registry entry with a checkpoint on disk (a re-downloaded builtin)
    prefers that writable copy. Unknown presets resolve to DEFAULT_PRESET.
    """
    if preset is None:
        model = cfg.get("model") if isinstance(cfg, dict) else None
        preset = (model or {}).get("preset") or DEFAULT_PRESET
    if isinstance(preset, str) and preset.startswith(INSTALLED_PREFIX):
        entry = _installed_entry(cfg, preset[len(INSTALLED_PREFIX):])
        if entry is not None:
            return entry.get("engine") or "whisper", entry.get("source_dir") or ""
        info = MODEL_DEFS[DEFAULT_PRESET]
        return info["engine"], preset_source(DEFAULT_PRESET)
    if not isinstance(preset, str) or preset not in MODEL_DEFS:
        preset = DEFAULT_PRESET
    info = MODEL_DEFS[preset]
    engine, source = info["engine"], preset_source(preset)
    entry = _installed_entry(cfg, preset)
    if entry is not None and os.path.isdir(entry.get("source_dir") or ""):
        engine, source = entry.get("engine") or engine, entry["source_dir"]
    return engine, source


def resolve_whisper_source(source):
    """A loadable faster-whisper source: a size string or an existing CT2 dir.

    A missing local CTranslate2 dir resolves to the bundled Cantonese fallback
    checkpoint so dictation never bricks offline; callers log the fallback
    themselves.
    """
    if isinstance(source, str) and os.path.isabs(source) and not os.path.isdir(source):
        return preset_source(_FALLBACK_PRESET)
    return source


def bundled_fallback_source():
    """Source path of the bundled Cantonese fallback checkpoint."""
    return preset_source(_FALLBACK_PRESET)


def engine_fallback_source():
    """Whisper source used when the funasr/auto engine fails at runtime.

    Prefers the bundled Cantonese checkpoint when it is on disk (offline-safe),
    otherwise falls back to the HF ``small`` size for a dev loop.
    """
    bundled = bundled_fallback_source()
    if os.path.isdir(bundled):
        return bundled
    return "small"


def label_of(preset, cfg=None):
    """Friendly display name for a preset id (falls back to the id itself)."""
    if isinstance(preset, str) and preset.startswith(INSTALLED_PREFIX):
        entry = _installed_entry(cfg, preset[len(INSTALLED_PREFIX):]) if cfg else None
        if entry is not None and entry.get("label"):
            return entry["label"]
        return preset[len(INSTALLED_PREFIX):]
    info = MODEL_DEFS.get(preset) if isinstance(preset, str) else None
    return info["label"] if info else preset


def preset_label(preset, cfg=None):
    """Friendly display name for a preset id (alias for label_of)."""
    return label_of(preset, cfg)


def preset_params(cfg):
    """Return the (engine, source, device, compute_type) tuple for the preset.

    `engine` is funasr / whisper / auto; `source` is a faster-whisper size
    string, an absolute CTranslate2 path, or None for SenseVoice/auto.
    """
    engine, source = resolve(cfg)
    device, compute_type = device_compute(cfg)
    return engine, source, device, compute_type


def has_local_model(cfg):
    """True when at least one usable local checkpoint exists for this config.

    A downloaded registry entry whose checkpoint dir is still on disk counts;
    so does an HF-size preset (faster-whisper fetches it on demand). An empty
    install with nothing usable is the fresh no-bundled-models state the
    warmup/startup notice redirects to 模型管理.
    """
    model = cfg.get("model") if isinstance(cfg, dict) else None
    preset = (model or {}).get("preset", DEFAULT_PRESET)
    engine, source = resolve(cfg, preset)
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
                   for e in _installed(cfg))
    return False


def preset_for_source(source):
    """Preset id whose checkpoint dir equals an absolute `source` path.

    Used to label transcripts when the engine reports the resolved (absolute)
    checkpoint path rather than the preset id picked by the user.
    """
    if not isinstance(source, str) or not os.path.isabs(source):
        return None
    for pid in PRESET_IDS:
        if preset_source(pid) == source:
            return pid
    return None


def device_compute(cfg):
    """(device, compute_type) with the CPU int8 derivation."""
    device = cfg["model"].get("device", "cuda")
    if device == "cpu":
        return device, "int8"
    return device, cfg["model"].get("compute_type", "float16")


def backend_label(cfg):
    """Human-readable current-model string (the one owner of this label).

    Tray, warmup log, ready notification and the settings window all read this
    string; the transcriber keeps only its per-transcript result attribution.
    """
    model = cfg["model"]
    preset = model.get("preset", DEFAULT_PRESET)
    engine, source = resolve(cfg, preset)
    device, compute_type = device_compute(cfg)
    if engine == "funasr":
        return f"SenseVoiceSmall ({device} {compute_type})"
    if engine == "auto":
        return f"Auto · SenseVoiceSmall + faster-whisper ({device} {compute_type})"
    label = label_of(preset, cfg)
    local = " · local" if isinstance(source, str) and os.path.isabs(source) else ""
    return f"{label} ({device} {compute_type}{local})"


# ---- GUI dropdown options ----

def bundled_preset_options(frozen=False):
    """Presets offered to the user: bundled-only when frozen, all in dev.

    The bundle ships no checkpoints, so a frozen build offers no preset by
    default; installed (downloaded) models are what the user actually picks.
    """
    if frozen or getattr(sys, "frozen", False):
        return BUNDLED_IDS
    return PRESET_OPTIONS


def installed_preset_options(cfg):
    """Preset ids for installed-but-not-builtin models.

    Only adopted builtin entries are excluded (their preset id already appears
    in the dropdown); with an empty BUNDLED_IDS every registry entry surfaces
    under its ``installed:`` id — which is what keeps the frozen dropdown
    non-empty after 模型管理 installs.
    """
    bundled_ids = set(BUNDLED_IDS)
    return [INSTALLED_PREFIX + e["id"] for e in _installed(cfg)
            if not e.get("builtin") and e["id"] not in bundled_ids]


def preset_options_for(cfg, frozen=None):
    """Model-page dropdown options: bundled presets + installed models.

    Adopted builtins already appear under their bundled preset id, so only
    non-builtin installed models add an ``installed:`` option. A frozen build
    with no bundled presets therefore shows exactly the downloaded models.
    """
    opts = list(bundled_preset_options(frozen))
    opts.extend(installed_preset_options(cfg))
    return tuple(opts)


# Catalog ids whose dropdown preset id differs from the catalog id.
_CATALOG_PRESET_IDS = {"whisper-large-v3-turbo": "whisper-turbo"}


def preset_for_catalog(model_id, cfg, frozen=None):
    """The 聽寫模型 dropdown value that selects this 模型目錄 model, or None.

    Built-in presets are tried first (``whisper-large-v3-turbo`` is offered as
    ``whisper-turbo``); catalog-only models only become selectable once
    installed, under ``installed:<id>``.
    """
    opts = preset_options_for(cfg, frozen)
    pid = _CATALOG_PRESET_IDS.get(model_id, model_id)
    if pid in opts:
        return pid
    installed = INSTALLED_PREFIX + model_id
    if installed in opts:
        return installed
    return None
