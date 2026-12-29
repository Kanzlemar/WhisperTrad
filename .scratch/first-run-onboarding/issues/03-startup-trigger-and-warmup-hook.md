# 03 — 啟動自動觸發新手導覽與下載後背景預熱

Status: open
Blocked by: 01, 02

## 目標

接通 `whispertrad.py` 啟動流程與 `settings_gui.serve`，令首次啟動自動彈出 `OnboardingWizard`（唔改 Tray 選單），並喺第 2 步裝完模型後觸發 `_warmup_models()` 背景預熱。

## 範圍
- `settings_gui.py`
  - `serve` / `_drain_reqs` 支援 `("onboarding", (cfg_path, on_model_installed), on_close)` 請求（保持對舊 `("settings", ...)` / `("log", ...)` tuple 向後相容）
- `whispertrad.py`
  - 新增 `open_onboarding_gui()`（共用 `_settings_win_lock` 防止同 `SettingsWindow` 重覆雙開）
  - 啟動流程（single-instance 成功、Tray 同 warmup thread 啟動後）：若 `not settings.onboarding_completed(current_settings())`，呼叫 `open_onboarding_gui()`
  - 傳入 `on_model_installed` callback：喺背景 daemon thread 觸發 `_warmup_models()`（避免阻塞 Qt UI thread）
  - 保持系統匣 Tray 選單原有 5 項，**唔新增**「新手導覽」項目
- `test_whispertrad.py`
  - `onboarding_completed == False` 時啟動會呼叫 `open_onboarding_gui()` 一次
  - `onboarding_completed == True` 時啟動唔會打開精靈
  - 已有 `SettingsWindow` 或精靈開啟中時唔會雙開
  - `on_model_installed` 喺背景觸發 warmup（唔喺呼叫 thread 阻塞）
  - Tray 選單項目集合唔變

## 完成標準
- `test_whispertrad.py` 全綠、全套 `unittest` 全綠、`tools/check.py` 全過
