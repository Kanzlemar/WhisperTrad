# ADR-0010 — 改用 Slim `uv` 啟動包按需下載 PyTorch / CUDA Runtime

- Status: Accepted
- Date: 2026-12-29

## Context

`v1.0.0` PyInstaller 全包免安裝版（[ADR-0005](0005-bundle-ships-no-models.md)
零模型）實測仍達 **6.11 GB 未壓縮 / 3.746 GB ZIP**（`compresslevel=6`），
遠超 GitHub Release **單檔 2 GB 上限**。

分析顯示 90%（5.48 GB）都係兩個唔同版本嘅 GPU CUDA Runtime 並存：
- `_internal/torch/lib`：3,500 MB（PyTorch 2.5.1+cu121 / cuDNN 9.1）
- `_internal/nvidia`：1,984 MB（CTranslate2 用嘅 pip nvidia-* 12.9 / cuDNN 9.24）

即使將重複 DLL 去重，剩低 ~4.3 GB 未壓縮仍好難穩定壓穿 2 GB ZIP 上限。

## Decision

`v1.0.0` 對外改用 **Slim `uv` 啟動包**（`WhisperTrad-v1.0.0-win64-slim.zip`）：

1. **發行包只含啟動器＋`uv.exe`＋`app/` 源碼**（目標 < 150 MB，遠低於 2 GB）：
   - `WhisperTrad.exe`：輕量 PyInstaller `--onedir` 視窗啟動器（只用 PySide6
     Core/Gui/Widgets，排除 torch/nvidia/funasr/faster_whisper/transformers 等）。
   - `uv.exe`：內置官方 `uv` 執行檔，用戶無需預裝 Python。
   - `app/`：WhisperTrad 全部非測試 `*.py`、`assets/whispertrad.ico`。
   - `runtime-requirements.txt`：鎖定並排除 `pyinstaller`/`speechbrain` 等非執行期套件。
   - `build.json` 與預設 `settings.json`（含 `general.onboarding_completed: false`）。
2. **首次啟動按需從官方 CDN 安裝 `runtime/`**：
   - 未就緒（`runtime/runtime-ready.json` 唔存在或 `requirements_sha256` 唔符）
     時顯示簡潔安裝視窗（顯卡／磁碟檢查、進度狀態、即時 log、取消／重試）。
   - 由內置 `uv.exe` 依序完成：`uv python install 3.10` →
     `uv venv runtime/venv` → `uv pip install -r runtime-requirements.txt`
     （`--extra-index-url https://download.pytorch.org/whl/cu121 --index-strategy unsafe-best-match`）
     → `import` 驗證並寫入 `runtime/runtime-ready.json`。
   - `UV_PYTHON_INSTALL_DIR` 與 `UV_CACHE_DIR` 全數鎖定喺 `runtime/` 之下，唔污染系統。
3. **日常啟動零額外負擔**：
   - `runtime/runtime-ready.json` 有效時，`slim_launcher.py` 喺 import PySide6 之前
     即刻用 `runtime/venv/Scripts/pythonw.exe` 啟動 `app/whispertrad.py` 並退出。
4. **3 個極細 app seams**：
   - `paths.py` 支援 `WHISPERTRAD_USER_ROOT`（讓 `app/` 與可寫資料根 `user_root` 分離）。
   - `transcriber.py` `nvidia_bin_dirs()` 改為優先檢查 `sys.prefix`（修正 venv 下
     搵唔到 `nvidia/*/bin` 嘅問題）。
   - `autostart.py` 支援 `WHISPERTRAD_LAUNCHER_EXE`（讓開機自啟動註冊 `WhisperTrad.exe`
     而唔係直接綁死 `runtime/venv/Scripts/pythonw.exe`）。

## Considered Options

- **2 卷分割 ZIP（`part1` + `part2` + `merge.bat`）**（拒）：用戶體驗較差（需下載兩個近 2 GB 檔再合併），且每次小改版都要重落 3.75 GB。
- **強制去重 `torch/lib` 與 `nvidia/*` DLL**（拒）：兩者屬唔同 CUDA/cuDNN 版本，風險高，且 ZIP 仍大概率超 2 GB。
- **外部空間託管單檔 ZIP**（拒）：增加維護外部存儲與斷鏈風險。
- **保留原有 `packaging/build.py`（全包版）**：唔刪除，繼續留作離線測試參考；對外 Release 改用 `packaging/build_slim.py`。

## Consequences

- GitHub Release 資產由 **3.75 GB 驟降到 ~60–130 MB**，下載飛快；日後更新 App 只要更新 `app/` 同 `WhisperTrad.exe`，若 `runtime-requirements.txt` 冇變就**零重下載**。
- 用戶首次開機多咗一步「安裝執行環境（約 3–4 GB，從官方 PyTorch / PyPI CDN 下載）」，之後再接原有 4 步 `OnboardingWizard` 下載模型。
- 需要喺 `paths.py`、`transcriber.py`、`autostart.py` 各加一個極細且有單元測試覆蓋嘅 seam。
- 必須保留 `packaging/build_slim.py` 驗證 `_internal` 唔含 `torch`/`nvidia` 且 exe 為正常 Medium Integrity。
