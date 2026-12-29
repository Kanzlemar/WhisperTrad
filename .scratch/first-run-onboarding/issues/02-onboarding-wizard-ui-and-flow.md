# 02 — 實作 4 步 `OnboardingWizard` UI 與互動流程

Status: done
Blocked by: 01

## 目標

喺 `settings_gui.py` 新增獨立視窗 `OnboardingWizard`（沿用 `_PALETTE` tokens，4 步精靈），重用現有元件唔重複造輪子，且唔破壞 `SettingsWindow` 既有 seam 與測試。

## 步驟與行為
1. **步驟 1 — 歡迎＋環境檢查**：顯示 `gpu_info.probe()` 摘要（GPU 名／總 VRAM／可用 VRAM／CUDA 狀態）、無預載模型提醒、解壓可寫目錄提醒；提供「稍後再設定（略過導覽）」同「開始設定 →」。
2. **步驟 2 — 下載模型**：重用 GPU 推薦邏輯＋完整 `_ModelManagerPage` 核心（完整目錄、搜尋框、實時進度／取消／刪除、自訂 repo）；下載完成即設 `model.preset = "installed:<id>"` 寫入 `config_store`，並呼叫可選 `on_model_installed` callback（供 Ticket 03 觸發背景 warmup）。未有 `model_resolution.has_local_model(cfg)` 時停用「下一步 →」並顯示說明文字；保留「← 上一步」同「稍後再設定（略過導覽）」。
3. **步驟 3 — 設定快捷鍵＋咪高峰**：重用 `HotkeyCapture`、錄音裝置下拉選單、`試咪` 按鈕＋音量條；撳「下一步 →」即透過 `config_store` 寫入 `hotkey` 同 `recording.device`。
4. **步驟 4 — 操作教學＋試講＋完成**：動態顯示目前熱鍵文字嘅 3 項操作（按住講→放開貼上、雙擊鎖定、系統匣 Tray）；可選「喺度試講」文字框；「開機自啟動」Switch（預設 `False`）。撳「完成」：呼叫 `autostart` 套用開機自啟動、寫入 `general.start_at_login` 與 `general.onboarding_completed = True`，關閉視窗。
5. **略過／關閉**：喺任何一步撳「稍後再設定（略過導覽）」或按 `X` 關閉視窗，都必須將 `general.onboarding_completed` 寫入 `True`（保留當時已儲存嘅模型／熱鍵設定）。

## 邊界與測試（`test_settings_gui.py`）
- 測試步驟切換（1→2→3→4、上一步回退）
- 第 2 步無模型時 `next_button.isEnabled() == False`；模擬裝完模型後自動啟用 `next_button`、寫入 `model.preset = "installed:<id>"`、並呼叫 `on_model_installed` 一次
- 第 2 步無模型時撳「稍後再設定」或關閉視窗仍可離開且寫入 `general.onboarding_completed == True`
- 第 3 步撳「下一步」即刻持久化 `hotkey` 同 `recording.device`
- 第 4 步顯示最新熱鍵文字、試講輸入框存在且可獲焦；撳「完成」套用 `autostart`（mock）並寫入 `onboarding_completed == True`
- 既有 `SettingsWindow` 測試全數維持通過

## 完成標準
- `test_settings_gui.py` 全綠、`tools/check.py --fast` 全過
