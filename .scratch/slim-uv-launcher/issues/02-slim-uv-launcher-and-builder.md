# 02 — Slim `uv` 啟動器與打包腳本

Status: open
Blocked by: 01

## 目標
建立獨立嘅 Slim 啟動器與打包管線，打出 `< 200 MB` 嘅 `WhisperTrad-v1.0.0-win64-slim.zip`，首次啟動透過內置 `uv.exe` 由官方 PyTorch / PyPI CDN 安裝 `runtime/`，完成後自動拉起 `app/whispertrad.py`。

## 範圍
- `packaging/runtime-requirements.txt`：乾淨鎖定執行期依賴（不含 `pyinstaller`、`speechbrain`、`openwakeword`）
- `packaging/slim_runtime.py`（純標準庫深模組，所有 `subprocess` 帶 `CREATE_NO_WINDOW`）：
  - `runtime_paths(exe_dir)`
  - `requirements_sha256(req_file)`
  - `is_runtime_ready(paths)`
  - `disk_space_check(exe_dir, min_gb=8.0)`
  - `uv_env(paths)`（鎖死 `UV_PYTHON_INSTALL_DIR` / `UV_CACHE_DIR` / `PYTHONUTF8=1`）
  - `build_steps(paths)`（4 步：install python 3.10 → venv → pip install cu121+pypi → verify imports）
  - `install_runtime(paths, on_stage=None, on_log=None, cancel_event=None, popen=None)`（寫 `runtime/bootstrap.log`，支援取消與重試，成功後原子寫 `runtime/runtime-ready.json`）
  - `launch_app(paths, popen=None)`（傳入 `WHISPERTRAD_USER_ROOT` 與 `WHISPERTRAD_LAUNCHER_EXE`，用 `pythonw.exe` 脫離啟動）
- `packaging/slim_launcher.py`：
  - Fast path：喺 import PySide6 之前檢查 `is_runtime_ready`，就緒即 spawn 並 exit 0
  - Bootstrap UI：PySide6 現代暗／光介面（`#22D2FF` accent），顯示磁碟檢查、4 步進度、展開式 log、開始／取消／重試掣；裝完即自動 launch App
- `packaging/WhisperTradSlim.spec`：PyInstaller `--onedir` 視窗啟動器，只包 PySide6 Core/Gui/Widgets（排除 torch/nvidia/funasr/faster_whisper/transformers/numpy/scipy/llvmlite 等）
- `packaging/build_slim.py`：喺指定 `--distpath` 產出 `WhisperTrad/`（`WhisperTrad.exe`, `_internal/`, `uv.exe`, `app/`, `build.json`, `runtime-requirements.txt`, `settings.json`），自檢 `_internal/` 零 torch/nvidia/models 及 Medium Integrity，支援 `--zip`、`--compresslevel`、`--uv-exe`
- `test_slim_runtime.py`：完整 mock 測試覆蓋全部路徑、SHA 指紋、失敗唔寫 marker、取消終止程序、啟動 env、磁碟檢查、`build_slim` 打包檢查
