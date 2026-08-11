# model_manager.py - the one deep seam for the 模型管理 (model manager) feature.
#
# Everything a caller must know: ``adopt_builtins``, ``installed``,
# ``catalog`` / ``search`` / ``recommend``, ``install``, ``uninstall``,
# ``can_uninstall`` and ``resolve_dir``. All registry mutations, the curated
# catalog + 語言→模型推介表, the install lifecycle and the delete rules live
# behind this seam. No Qt, no huggingface_hub, no GPU imports at module
# import time (mirrors the settings module's dependency discipline).
#
# The network + conversion machinery is an injectable hub backend (the
# "acquirer"), the only thing that touches the outside world — tests fake it.
import copy
import os
import re
import shutil

import paths
import settings as settings_mod


# ---- curated bundled metadata ----

# The 模型目錄 (curated catalog). `convert` marks Whisper-architecture HF
# fine-tunes that need in-app CTranslate2 conversion before they are loadable.
CATALOG = {
    "sensevoice": {
        "engine": "funasr",
        "repo": "FunAudioLLM/SenseVoiceSmall",
        "languages": ["zh", "yue", "en", "ja", "ko"],
        "size_bytes": 940_000_000,
        "description": "SenseVoiceSmall: 快 (~5x Whisper small), 官方支援 "
                       "中/粵/英/日/韓, 非自迴歸架構.",
        "convert": False,
    },
    "whisper-tiny": {
        "engine": "whisper",
        "repo": "Systran/faster-whisper-tiny",
        "languages": ["多語言"],
        "size_bytes": 75_000_000,
        "description": "Whisper tiny: 最細最快, 質素最低, 適合慳資源.",
        "convert": False,
    },
    "whisper-base": {
        "engine": "whisper",
        "repo": "Systran/faster-whisper-base",
        "languages": ["多語言"],
        "size_bytes": 145_000_000,
        "description": "Whisper base: 細, 中英都仲可以.",
        "convert": False,
    },
    "whisper-small": {
        "engine": "whisper",
        "repo": "Systran/faster-whisper-small",
        "languages": ["多語言"],
        "size_bytes": 480_000_000,
        "description": "Whisper small: 平衡之選, 多語言通用.",
        "convert": False,
    },
    "whisper-medium": {
        "engine": "whisper",
        "repo": "Systran/faster-whisper-medium",
        "languages": ["多語言"],
        "size_bytes": 1_500_000_000,
        "description": "Whisper medium: 準過 small, 大過 small.",
        "convert": False,
    },
    "whisper-large-v3": {
        "engine": "whisper",
        "repo": "Systran/faster-whisper-large-v3",
        "languages": ["多語言"],
        "size_bytes": 2_900_000_000,
        "description": "Whisper large-v3: 最準, 覆蓋 ~99 語言, 最食顯卡.",
        "convert": False,
    },
    "whisper-large-v3-turbo": {
        "engine": "whisper",
        "repo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
        "languages": ["多語言"],
        "size_bytes": 1_620_000_000,
        "description": "Whisper large-v3-turbo: 大型模型質素 + 快, 常用推介.",
        "convert": False,
    },
    "whisper-small-cantonese": {
        "engine": "whisper",
        "repo": "alvanlii/whisper-small-cantonese",
        "languages": ["yue", "zh", "en"],
        "size_bytes": 480_000_000,
        "description": "Whisper small 廣東話 fine-tune (alvanlii), 轉換後即用.",
        "convert": True,
    },
    "whisper-large-v2-cantonese": {
        "engine": "whisper",
        "repo": "simonl0909/whisper-large-v2-cantonese",
        "languages": ["yue", "zh", "en"],
        "size_bytes": 1_490_000_000,
        "description": "Whisper large-v2 廣東話 fine-tune (simonl0909), "
                       "跟機 default, 轉換後即用.",
        "convert": True,
    },
}

# 語言→模型推介表: language -> ordered catalog ids (by recommendation rank).
LANGUAGE_SHORTLIST = {
    "ja": ["whisper-large-v3-turbo", "sensevoice", "whisper-large-v3"],
    "ko": ["whisper-large-v3", "whisper-large-v3-turbo", "sensevoice"],
    "en": ["whisper-large-v3-turbo", "whisper-large-v3", "sensevoice"],
    "yue": ["whisper-large-v2-cantonese", "sensevoice", "whisper-large-v3"],
    "zh": ["sensevoice", "whisper-large-v3"],
}

# Search aliases -> canonical language key. Ordered: longer terms first so
# "日文" matches before generic terms.
LANGUAGE_ALIASES = [
    ("日文", "ja"), ("日本語", "ja"), ("japanese", "ja"), ("japan", "ja"),
    ("ja", "ja"), ("日語", "ja"), ("日", "ja"),
    ("韓文", "ko"), ("韓語", "ko"), ("한국어", "ko"), ("korean", "ko"),
    ("korea", "ko"), ("ko", "ko"),
    ("英文", "en"), ("english", "en"), ("eng", "en"), ("en", "en"),
    ("英文", "en"), ("英文", "en"),
    ("廣東話", "yue"), ("粵語", "yue"), ("cantonese", "yue"), ("yue", "yue"),
    ("中文", "zh"), ("普通話", "zh"), ("chinese", "zh"), ("zh", "zh"),
    ("mandarin", "zh"), ("國語", "zh"), ("简体", "zh"), ("简体中文", "zh"),
]

# Bundled models shipped with the app; adopted into the registry on first run.
# `source_dir` for whisper fine-tunes points at the bundled CT2 checkpoint;
# SenseVoice points at the bundled snapshot folder.
_BUNDLED = {
    "sensevoice": {
        "engine": "funasr",
        "repo": "FunAudioLLM/SenseVoiceSmall",
        "languages": ["zh", "yue", "en", "ja", "ko"],
        "label": "SenseVoiceSmall",
    },
    "whisper-small-cantonese": {
        "engine": "whisper",
        "repo": "alvanlii/whisper-small-cantonese",
        "languages": ["yue", "zh", "en"],
    },
    "whisper-large-v2-cantonese": {
        "engine": "whisper",
        "repo": "simonl0909/whisper-large-v2-cantonese",
        "languages": ["yue", "zh", "en"],
    },
}


# ---- registry + adoption ----

def adopt_builtins(cfg):
    """Return a config with bundled models adopted into the 已安裝模型 registry.

    Idempotent: bundled ids already present are left untouched and user
    installs are never clobbered. Adopted entries carry ``builtin: True`` and
    their source dir resolves to the bundled location.
    """
    cfg = copy.deepcopy(cfg)
    installed = list(settings_mod.installed_models(cfg))
    present = {e["id"] for e in installed}
    for pid, meta in _BUNDLED.items():
        if pid in present:
            continue
        entry = {
            "id": pid,
            "engine": meta["engine"],
            "repo": meta["repo"],
            "source_dir": _bundled_source_dir(pid),
            "languages": meta["languages"],
            "size_bytes": None,
            "builtin": True,
            "label": meta.get("label") or settings_mod.preset_label(pid),
        }
        installed.append(entry)
    cfg["model"]["installed"] = installed
    return cfg


def _bundled_source_dir(pid):
    """Absolute bundled checkpoint dir for a bundled preset id."""
    if pid == "sensevoice":
        return os.path.join(paths.models_dir(), "sensevoice")
    source = settings_mod.PRESETS.get(pid, {}).get("source")
    if isinstance(source, str) and os.path.isabs(source):
        return source
    return os.path.join(paths.models_dir(), pid)


def installed(cfg):
    """The 已安裝模型 registry list (validated)."""
    return settings_mod.installed_models(cfg)


def installed_entry(cfg, model_id):
    """Registry entry by id, or None."""
    return settings_mod.installed_entry(cfg, model_id)


def installed_for_source(cfg, source):
    """Registry entry whose source_dir equals an absolute `source` path."""
    return settings_mod.installed_for_source(cfg, source)


def resolve_dir(entry):
    """The on-disk checkpoint dir for an installed entry."""
    if not isinstance(entry, dict):
        return ""
    return entry.get("source_dir") or ""


def is_installed(cfg, catalog_id):
    """True when a catalog id (or its preset id) is in the registry."""
    return settings_mod.installed_entry(cfg, catalog_id) is not None or \
        catalog_id in {e["id"] for e in installed(cfg)}


# ---- catalog + search + recommendation ----

def catalog():
    """The 模型目錄 as {catalog_id: entry} (entry + curated description)."""
    return {pid: _entry_with_id(pid) for pid in CATALOG}


def _entry_with_id(pid):
    entry = copy.deepcopy(CATALOG[pid])
    entry["id"] = pid
    return entry


def search(query):
    """Filter the catalog by a free-text query.

    Matches the curated 語言→模型推介表 aliases (日文/日本語/japanese/ja ...)
    and any substring of a model's id, repo, languages, or description.
    """
    q = (query or "").strip().lower()
    if not q:
        return [_entry_with_id(pid) for pid in CATALOG]
    lang = _alias_language(q)
    if lang is not None:
        return _recommended_entries(lang)
    matched = []
    for pid, entry in CATALOG.items():
        haystack = " ".join([pid, entry["repo"],
                             (entry.get("description") or ""),
                             " ".join(entry["languages"])]).lower()
        if q in haystack:
            matched.append(_entry_with_id(pid))
    return matched


def recommend(language):
    """The curated 語言→模型推介 shortlist for a language key."""
    return _recommended_entries(language)


def _alias_language(q):
    for term, lang in LANGUAGE_ALIASES:
        if term in q:
            return lang
    return None


def _recommended_entries(lang):
    if lang in LANGUAGE_SHORTLIST:
        ids = LANGUAGE_SHORTLIST[lang]
        return [_entry_with_id(i) for i in ids if i in CATALOG]
    return []


def language_label(lang):
    """Display label for a canonical language key (ja -> 日文)."""
    return {
        "ja": "日文", "ko": "韓文", "en": "英文",
        "yue": "廣東話", "zh": "中文",
    }.get(lang, lang)


# ---- install ----

def install(cfg, spec, backend, progress=None, cancel=None, base_dir=None):
    """Install a model through a hub backend and register it.

    ``spec`` carries id/engine/repo/convert/languages/size_bytes/label. The
    backend is injected (the only network-touching piece); tests fake it with
    local fixture copies. Returns an updated config with the model registered.
    Raises ``RuntimeError`` on a blocked install or backend failure.
    """
    entry_id = spec["id"]
    existing = settings_mod.installed_entry(cfg, entry_id)
    if existing is not None and os.path.isdir(existing.get("source_dir") or ""):
        raise RuntimeError("模型已經安裝: " + entry_id)
    dest = os.path.join(base_dir or paths.user_models_dir(), entry_id)
    _check_disk(dest, spec, backend)
    _clean_dest(dest)
    os.makedirs(dest)
    try:
        backend.install(spec, dest, progress or _noop, cancel)
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    new_entry = {
        "id": entry_id,
        "engine": spec["engine"],
        "repo": spec["repo"],
        "source_dir": dest,
        "languages": spec.get("languages") or [],
        "size_bytes": spec.get("size_bytes"),
        "builtin": False,
        "label": spec.get("label") or _clean_label(spec["repo"]),
    }
    cfg = copy.deepcopy(cfg)
    cfg["model"]["installed"] = [
        e for e in settings_mod.installed_models(cfg) if e["id"] != entry_id
    ] + [new_entry]
    return cfg


def spec_from_repo(repo_id):
    """Build an install spec for a custom Hugging Face repo id (自訂 repo 安裝).

    Format (CT2 vs openai-whisper) is detected at install time, so
    ``convert`` is left None here.
    """
    repo_id = (repo_id or "").strip()
    if "/" not in repo_id:
        raise RuntimeError("Hugging Face repo 格式要係 owner/name")
    name = repo_id.split("/")[-1]
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name)
    return {
        "id": slug,
        "engine": "whisper",
        "repo": repo_id,
        "convert": None,
        "languages": ["多語言"],
        "size_bytes": None,
        "label": name,
    }


def _clean_label(repo):
    return repo.split("/")[-1].replace("-", " ").title()


def _noop(*args, **kwargs):
    return None


def _check_disk(dest, spec, backend):
    """Refuse an install that won't fit (conversion needs ~2x the bytes)."""
    try:
        planned = backend.planned_size(spec)
    except Exception:
        planned = spec.get("size_bytes")
    if not planned:
        return
    needed = planned * (2 if spec.get("convert") else 1)
    parent = os.path.dirname(dest) or dest
    try:
        usage = shutil.disk_usage(parent)
    except OSError:
        return
    if usage.free < needed:
        raise RuntimeError("磁碟空間不足: 需要 ~%.1f GB, 得返 %.1f GB"
                           % (needed / 1e9, usage.free / 1e9))


def _clean_dest(dest):
    if os.path.lexists(dest):
        shutil.rmtree(dest, ignore_errors=True)


# ---- delete ----

def can_uninstall(cfg, model_id):
    """Why deleting `model_id` is blocked, or None when it is allowed.

    模型刪除規則: the active preset's model and the very last remaining model
    are protected.
    """
    entry = settings_mod.installed_entry(cfg, model_id)
    if entry is None:
        return "模型未安裝"
    if _is_active(cfg, model_id):
        return "呢個係而家 active 緊嘅模型, 請先轉去第二個"
    if len(settings_mod.installed_models(cfg)) <= 1:
        return "要至少留返一個模型"
    return None


def _is_active(cfg, model_id):
    preset = cfg.get("model", {}).get("preset", "")
    if preset == model_id:
        return True
    if preset.startswith(settings_mod.INSTALLED_PREFIX) and \
            preset[len(settings_mod.INSTALLED_PREFIX):] == model_id:
        return True
    return False


def uninstall(cfg, model_id):
    """Delete an installed model: remove files + drop it from the registry.

    Returns the updated config. Raises ``RuntimeError`` when the delete is
    blocked (see :func:`can_uninstall`).
    """
    reason = can_uninstall(cfg, model_id)
    if reason:
        raise RuntimeError(reason)
    cfg = copy.deepcopy(cfg)
    entry = settings_mod.installed_entry(cfg, model_id)
    kept = [e for e in settings_mod.installed_models(cfg) if e["id"] != model_id]
    cfg["model"]["installed"] = kept
    if entry:
        _remove_files(entry["source_dir"])
    return cfg


def _remove_files(directory):
    """Physically delete a checkpoint dir if it exists; swallow read-only errors."""
    if not directory or not os.path.isdir(directory):
        return
    try:
        shutil.rmtree(directory)
    except OSError:
        pass  # read-only install location (e.g. Program Files): surface at save
