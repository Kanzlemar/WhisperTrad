# model_fit.py - pure VRAM 適合度 and 模型建議 logic for GPU 分析.
#
# No Qt, no GPU calls, no I/O: it combines a GPU snapshot's total VRAM with the
# measured VRAM 需求 table (model_manager) and the 語言→模型推薦表.
#
# 適合度 (fit): 夠 = total >= 建議; 勉強 = total >= 最低; 唔夠 = below 最低.
# 建議 (recommendation): the first shortlist model whose 最低 the GPU meets
# (「勉強」 still counts, and is labelled); None when nothing meets 最低.
# GPU is only a threshold — it never reorders the language shortlist.
import model_manager
import model_resolution
from transcriber import resolve_compute_type

GOOD = "good"
TIGHT = "tight"
LOW = "low"
UNASSESSED = "unassessed"


def shortlist_language(language):
    """The 語言→模型推薦表 key for a dictation language setting.

    ``auto`` is treated as 廣東話 (yue); zh-CN / zh-TW both use the zh table.
    """
    lang = language or "auto"
    if lang == "auto":
        return "yue"
    if lang.startswith("zh"):
        return "zh"
    return lang


def fit_level(total_mib, min_mib, rec_mib):
    """夠 / 勉強 / 唔夠, or 未評估 when the total or the requirement is unknown."""
    if total_mib is None or min_mib is None:
        return UNASSESSED
    if total_mib >= rec_mib:
        return GOOD
    if total_mib >= min_mib:
        return TIGHT
    return LOW


def effective_compute_type(model_id, requested, supported=None):
    """The compute type the app will really use for this model.

    SenseVoice (funasr) is hardcoded to float16 by its loader and ignores
    model.compute_type; Whisper goes through the same resolve_compute_type the
    transcriber uses (``supported`` is the probe's CUDA compute type set).
    """
    if model_resolution.engine_of(model_id) == "funasr":
        return "float16"
    requested = requested or "auto"
    if supported is None:
        return resolve_compute_type("cuda", requested)
    supported_set = set(supported)
    if not supported_set and requested == "auto":
        return None
    return resolve_compute_type(
        "cuda", requested, supported_getter=lambda _device: supported_set)


def requirement(model_id, requested_compute_type, supported=None):
    """{min_mib, rec_mib, compute_type} for a catalog model, or None (未評估)."""
    compute_type = effective_compute_type(
        model_id, requested_compute_type, supported)
    if compute_type is None:
        return None
    req = model_manager.vram_requirement(model_id, compute_type)
    if req is None:
        return None
    return {"min_mib": req["min_mib"], "rec_mib": req["rec_mib"],
            "compute_type": compute_type}


def model_fit(model_id, total_mib, requested_compute_type, supported=None):
    """適合度 for one model; 未評估 when there is no measured requirement."""
    req = requirement(model_id, requested_compute_type, supported)
    if req is None:
        return UNASSESSED
    return fit_level(total_mib, req["min_mib"], req["rec_mib"])


def recommend(language, total_mib, requested_compute_type, supported=None):
    """The first shortlist model whose 最低 VRAM the GPU's total meets.

    Returns {"model_id", "level", "language", "min_mib", "rec_mib",
    "compute_type"} or None when no shortlist model meets 最低.
    """
    lang = shortlist_language(language)
    for model_id in model_manager.LANGUAGE_SHORTLIST.get(lang, []):
        req = requirement(model_id, requested_compute_type, supported)
        if req is None:
            continue
        level = fit_level(total_mib, req["min_mib"], req["rec_mib"])
        if level in (GOOD, TIGHT):
            out = {"model_id": model_id, "level": level, "language": lang}
            out.update(req)
            return out
    return None
