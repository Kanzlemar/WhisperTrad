# Spec — 按引擎與 GPU 分拆 Runtime 依賴（`v1.1`）

相關決策：[ADR-0011](../../docs/adr/0011-per-engine-runtime-profiles.md)、
[ADR-0010](../../docs/adr/0010-slim-uv-launcher-distribution.md)、
[glossary.md](../../docs/glossary.md)。

## 目標
將 Slim 啟動包嘅依賴安裝由「一次過裝齊全部 5.6 GB」改為：
1. 首次啟動只裝輕量 `core`（秒開 `OnboardingWizard`）；
2. 用戶下載邊款模型時，自動按 `engine`、`convert` 同有無 NVIDIA GPU（`nvidia-smi`）補裝對應嘅 `whisper-*` / `funasr-*` / `convert` profile；
3. 開發機（非 Slim 環境）保持完全 no-op 零影響。

## 切分（Issues，全部交 `dsh` 實作）
1. `01-runtime-deps-and-profiles.md` — 6 個 `packaging/requirements-*.txt` 鎖定檔、`runtime_deps.py` 深模組、`test_runtime_deps.py`
2. `02-slim-launcher-core-only.md` — `slim_runtime.py`、`slim_launcher.py`、`WhisperTradSlim.spec`、`build_slim.py` 改用 `core` profile + `<out>/requirements/` + 測試
3. `03-model-install-auto-deps-and-release.md` — `gpu_info.py`（未裝引擎時區分 GPU 可用）、`_ModelInstall` 自動補裝依賴 + 測試 + `README.md` + `build_slim.py` 驗證打包

## 驗證門檻
- 全套 `tools/check.py`（static guardrails + 所有 unittest）全綠。
- repo 外打包 `WhisperTrad-v1.1.0-win64-slim.zip`，驗證 `requirements/requirements-*.txt` 齊全、`_internal/` 零重型套件、`integrity OK`、ZIP 遠低於 2 GB。
