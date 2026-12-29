# 03 — 模型安裝按需補齊依賴、`gpu_info` 改善、測試與打包

Status: open
Blocked by: 01, 02

## 目標
接通 `_ModelInstall` 同 `runtime_deps.ensure_engine_deps`，改善未裝引擎時嘅 `gpu_info` 提示，更新 `README.md` 同完成 repo 外打包驗證。

## 範圍
- `gpu_info.py`：當 `nvidia-smi` 成功但未裝 `ctranslate2`/`torch` 時，`cuda_reason` 清楚標示「未安裝 AI 引擎」（唔好混淆做「顯卡唔支援」）。
- `settings_gui.py`：
  - `_ModelInstall` 喺 `mm.install(...)` 之前呼叫 `runtime_deps.ensure_engine_deps(self.spec, ...)`，發送 `status="installing_deps"`（支援 cancel_event 取消與失敗報錯，中止於下載模型之前）。
  - `_ModelManagerPage._PROGRESS_LABEL` / `_STATUS_LABEL` 加 `"installing_deps": "安裝引擎組件…"`；`OnboardingWizard` 第 2 步提示文字補充「下載模型時會自動補裝對應引擎組件（僅該引擎首次需要）」。
  - `SettingsWindow` / `OnboardingWizard` 既有行為與測試 100% 維持通過。
- `test_gpu_info.py`、`test_settings_gui.py`：補齊正向＋負面測試（非 Slim 環境 no-op、缺依賴時先裝依賴再裝模型、依賴安裝取消／失敗唔呼叫 `mm.install`、無 GPU 時揀 `*-cpu`、未裝引擎時 `gpu_info` 狀態清晰）。
- `README.md`：更新兩階段安裝說明（核心環境 ~150 MB → 揀模型按需補裝 Whisper/SenseVoice/CPU 依賴）。
- 跑全套 `tools/check.py` 同 repo 外打包 `build_slim.py` 實測大細與完整性。
