# 02 — Slim 啟動器改為首次只裝 `core`

Status: open
Blocked by: 01

## 目標
將 `slim_runtime.py`、`slim_launcher.py`、`WhisperTradSlim.spec`、`build_slim.py` 同 `test_slim_runtime.py` 升級為只喺首次 bootstrap 安裝 `core` profile（`schema: 2`），並打包全部 6 個 `requirements-*.txt` 入 `<out>/requirements/`。

## 範圍
- `packaging/slim_runtime.py`：委派去 `runtime_deps.py`（重用 `runtime_paths`、`is_profile_ready`、`install_profiles`、`uv_env`），`is_runtime_ready(paths)` 只檢查 `core` profile 已就緒；`build_core_steps`（python 3.10 → venv → `core` → verify core）；`disk_space_check` 預設門檻 `min_gb=2.0`。
- `packaging/slim_launcher.py`：文案更新為「首次安裝輕量核心環境（約 150 MB，稍後揀模型時會自動下載對應引擎組件）」；`MIN_FREE_GB = 2.0`；進度條 `0..4`。
- `packaging/WhisperTradSlim.spec`：`hiddenimports=["slim_runtime", "runtime_deps"]`。
- `packaging/build_slim.py`：複製全部 `packaging/requirements-*.txt` → `<out>/requirements/`；更新 `REQUIRED_FILES` 與 `verify_slim_bundle`（檢查 `requirements/requirements-core.txt` 同其餘 5 個 profile 齊全，`_internal/` 仍零重型套件，exe Medium Integrity）。
- 更新 `test_slim_runtime.py`（覆蓋 `schema: 2`、舊 `schema: 1` 自動視為未就緒、core-only 4 步、缺任何 profile 檔 `verify_slim_bundle` 失敗）。
