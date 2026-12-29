# 01 — 6 個鎖定 Profile 與 `runtime_deps.py` 深模組

Status: done

## 目標
建立單一真相來源嘅 6 個 `packaging/requirements-*.txt` 鎖定檔同純標準庫深模組 `runtime_deps.py`（連完整 `test_runtime_deps.py`）。

## 範圍
- 用 `uv pip compile`（Windows x64, Python 3.10）生成以下 6 個檔：
  - `packaging/requirements-core.txt`
  - `packaging/requirements-whisper-cuda.txt`
  - `packaging/requirements-whisper-cpu.txt`
  - `packaging/requirements-funasr-cuda.txt`（`torch==2.5.1+cu121`, `torchaudio==2.5.1+cu121`, `funasr==1.4.1`）
  - `packaging/requirements-funasr-cpu.txt`（`torch==2.5.1+cpu`, `torchaudio==2.5.1+cpu`, `funasr==1.4.1`）
  - `packaging/requirements-convert.txt`（`transformers==5.14.1`, `tokenizers==0.22.2`, `safetensors==0.8.0`）
- 刪除已由上述取代嘅 `packaging/runtime-requirements.txt`（避免雙份真相）。
- 新增 `runtime_deps.py`（純 stdlib，帶 `CREATE_NO_WINDOW`）：
  - `SCHEMA_VERSION = 2`
  - `PROFILES`、`PROFILE_INDEX_ARGS`、`PROFILE_VERIFY_CODE`、`PROFILE_LABELS`
  - `runtime_paths(exe_dir)`（`req_dir = <exe_dir>/requirements`）
  - `is_slim_managed(exe_dir=None)`（檢查 `uv.exe` 同 `requirements/requirements-core.txt` 都存在）
  - `required_profiles(engine, convert=False, cuda_available=True)`
  - `detect_cuda_available(probe=None)`（透過 `gpu_info.probe()` 嘅 `ok` / `total_mib` 判斷有無 NVIDIA GPU，唔依賴已裝 `torch`）
  - `read_marker(paths)` / `write_marker(paths, profiles_map)` / `is_profile_ready(paths, profile)` / `missing_profiles(paths, profiles)`
  - `install_profiles(paths, profiles, ensure_venv=False, on_stage=None, on_log=None, cancel_event=None, popen=None)`（每個 profile 裝完即 verify import，成功先原子更新 `runtime-ready.json`；失敗／取消絕唔寫該 profile）
  - `ensure_engine_deps(spec, user_root=None, cuda_available=None, on_stage=None, on_log=None, cancel_event=None, popen=None)`（非 Slim 環境直接 no-op 回 `[]`）
- 新增 `test_runtime_deps.py` 覆蓋全部正向、邊界與負面測試。
