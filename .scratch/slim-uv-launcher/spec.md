# Spec — Slim `uv` 啟動包（`v1.0.0` 對外發佈）

相關決策：[ADR-0010](../../docs/adr/0010-slim-uv-launcher-distribution.md)、
[ADR-0009](../../docs/adr/0009-first-run-onboarding-wizard.md)、
[glossary.md](../../docs/glossary.md)。

## 目標
將 `v1.0.0` 對外免安裝 ZIP 由 3.746 GB 縮減至 **< 150 MB**（遠低於 GitHub Release 2 GB 上限）：
用戶解壓後雙擊 `WhisperTrad.exe`，首次由內置 `uv.exe` 從官方 PyTorch / PyPI CDN 安裝
獨立 Python 3.10 + CUDA AI 環境到 `runtime/`，之後無縫進入 4 步「新手導覽」下載模型。

## 切分（Issues）
1. `01-venv-path-and-autostart-seams.md` — `paths.py`、`transcriber.py`、`autostart.py` 最小 seam 與測試
2. `02-slim-uv-launcher-and-builder.md` — `runtime-requirements.txt`、`slim_runtime.py`、`slim_launcher.py`、`WhisperTradSlim.spec`、`build_slim.py` 與測試

## 驗證門檻
- 全套 `unittest discover -p "test_*.py"` 與 `tools/check.py` 全綠。
- 喺 repo 外 `D:\WhisperTrad-v1.0.0-slim-release\` 實測 `build_slim.py`：
  - 產出 `WhisperTrad-v1.0.0-win64-slim.zip`（確認遠低於 2 GB，目標 < 200 MB）
  - `_internal/` 唔含 `torch/`、`nvidia/`、`models/`
  - `WhisperTrad.exe` 為正常 Medium Integrity（`integrity OK`）
  - 實機確認 `runtime-requirements.txt` 可由 `uv pip install` 順利解析並寫入 `build.json` / `settings.json` (`onboarding_completed: false`)
