# gpu_info.py - the one reader of the current machine's GPU (GPU 分析).
#
# probe() returns a plain snapshot dict for the Settings 「GPU 與建議」 tile:
#
#   ok            nvidia-smi gave us a name + VRAM numbers
#   name          e.g. "NVIDIA GeForce RTX 3080"
#   total_mib     total VRAM of GPU 0 (the CUDA device the app uses)
#   free_mib      free VRAM at probe time
#   cuda_usable   ctranslate2 can actually see a CUDA device with a compute type
#   cuda_reason   why CUDA is unusable ("" when usable)
#   compute_types sorted CUDA compute types ctranslate2 reports
#   error         why the nvidia-smi read failed ("" when ok)
#
# It never raises: every failure lands in the snapshot. nvidia-smi supplies the
# name and VRAM; ctranslate2 decides whether CUDA is really usable by this
# install (nvidia-smi being present is not enough). Both seams are injectable
# so the tests never touch the machine.
import subprocess

_SMI_QUERY = "name,memory.total,memory.free"
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def empty_snapshot(error="", cuda_reason=""):
    """Blank GPU snapshot dict (shared by probe() and GUI fallback)."""
    return {
        "ok": False, "name": "", "total_mib": None, "free_mib": None,
        "cuda_usable": False, "cuda_reason": cuda_reason, "compute_types": [],
        "error": error,
    }


def _run_smi():
    kwargs = {"capture_output": True, "text": True, "timeout": 5}
    if _CREATE_NO_WINDOW:
        kwargs["creationflags"] = _CREATE_NO_WINDOW
    return subprocess.run(
        ["nvidia-smi", "--query-gpu=" + _SMI_QUERY,
         "--format=csv,noheader,nounits"],
        **kwargs)


def _parse_smi(text):
    """(name, total_mib, free_mib) from GPU 0 (the first non-empty row)."""
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3:
            return None
        try:
            total = int(float(parts[1]))
            free = int(float(parts[2]))
        except ValueError:
            return None
        return parts[0], total, free
    return None


def _default_cuda_probe():
    import ctranslate2
    count = ctranslate2.get_cuda_device_count()
    types = []
    if count:
        types = sorted(ctranslate2.get_supported_compute_types("cuda"))
    return count, types


def probe(runner=None, cuda_probe=None):
    """Return the GPU snapshot dict (see module docstring). Never raises."""
    runner = runner or _run_smi
    cuda_probe = cuda_probe or _default_cuda_probe
    snap = empty_snapshot()

    try:
        result = runner()
        returncode = getattr(result, "returncode", 0)
        stdout = getattr(result, "stdout", "") or ""
        stderr = getattr(result, "stderr", "") or ""
        if returncode != 0:
            snap["error"] = (stderr or "").strip() or "nvidia-smi 失敗"
        else:
            parsed = _parse_smi(stdout)
            if parsed is None:
                snap["error"] = "讀唔到 nvidia-smi 嘅輸出"
            else:
                snap["ok"] = True
                snap["name"], snap["total_mib"], snap["free_mib"] = parsed
    except FileNotFoundError:
        snap["error"] = "搵唔到 nvidia-smi"
    except subprocess.TimeoutExpired:
        snap["error"] = "nvidia-smi 逾時"
    except Exception as exc:  # noqa: BLE001 - a probe must never crash the GUI
        snap["error"] = str(exc) or type(exc).__name__

    try:
        count, types = cuda_probe()
        snap["compute_types"] = list(types or [])
        if count > 0 and snap["compute_types"]:
            snap["cuda_usable"] = True
        elif count <= 0:
            snap["cuda_reason"] = "ctranslate2 見唔到 CUDA 裝置"
        else:
            snap["cuda_reason"] = "ctranslate2 冇支援嘅 CUDA compute type"
    except ImportError:
        # The Slim bundle ships without engine packages until the first
        # model install; the GPU itself is fine, the AI engine is just absent.
        snap["cuda_reason"] = "未安裝 AI 引擎（下載模型時會自動安裝）"
    except Exception as exc:  # noqa: BLE001
        snap["cuda_reason"] = ("ctranslate2 問唔到 CUDA：%s"
                               % (str(exc) or type(exc).__name__))

    return snap
