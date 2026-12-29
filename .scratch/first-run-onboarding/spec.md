# Spec — 首次啟動「新手導覽」與 `v1.0.0` 免安裝版發佈

## 目標

為 `v1.0.0` 免安裝版（Portable ZIP，跟 ADR-0005 唔捆任何模型）補齊首次啟動導覽體驗：
新用戶第一次雙擊 `WhisperTrad.exe` 即刻見到 4 步「新手導覽」精靈，順利下載模型、
設好快捷鍵與試咪、睇明操作並可即場試講，之後再完成 `v1.0.0` 免安裝版打包與 GitHub Release。

相關決策：[ADR-0009](../../docs/adr/0009-first-run-onboarding-wizard.md)、
[glossary.md](../../docs/glossary.md)。

## 已鎖定設計

### 1. 狀態與觸發
- `settings.json` 新增 `general.onboarding_completed`（bool，預設 `false`）。
- 唔做由 `model.installed` 推斷嘅隱性遷移。
- `packaging/build.py` 嘅預設 `SETTINGS` 明確包含 `"general": {"start_at_login": false, "onboarding_completed": false}`。
- `whispertrad.py` 啟動（single-instance 成功、Tray 啟動後）若 `not settings.onboarding_completed(cfg)`，自動經 `_settings_gui_reqs` 打開新手導覽（與 `SettingsWindow` 共用 GUI thread 與視窗鎖）。
- 主動撳「稍後再設定（略過導覽）」、按右上角 `X` 關閉，或撳第 4 步「完成」，一律將 `general.onboarding_completed` 原子寫入 `true`（via `config_store`）。
- 唔加 Tray 選單重開項，亦唔喺 `SettingsWindow` 頁腳加連結。

### 2. 4 步「新手導覽」精靈（`OnboardingWizard`）
沿用 `settings_gui.py` `_PALETTE` tokens（光／暗跟系統、預設 `#22D2FF` accent），唔重複造輪子：

1. **歡迎＋環境檢查**
   - 顯示 `gpu_info.probe()` 結果（顯卡名、總 VRAM、可用 VRAM、CUDA 狀態）。
   - 提醒免安裝版未預載模型、建議將整個資料夾放喺可寫目錄（唔好放 `Program Files`）。
   - 按鈕：「稍後再設定（略過導覽）」、「開始設定 →」。
2. **下載模型**
   - 頂部顯示 GPU 建議首裝摘要，下面直接重用 `_ModelManagerPage` 核心：完整模型目錄、搜尋框、實時進度／取消／刪除、自訂 repo 輸入框。
   - 模型安裝成功後：**自動設 `model.preset = "installed:<id>"`**（並經 `config_store` 落碟），同時觸發主程式嘅背景 warmup callback。
   - **「下一步 →」gate**：`not model_resolution.has_local_model(cfg)` 時停用按鈕並顯示提示「請先下載至少一個模型，或按『稍後再設定』略過」。
   - 保留「← 上一步」、「稍後再設定（略過導覽）」。
3. **設定快捷鍵＋咪高峰**
   - 重用 `HotkeyCapture`（預設 `Ctrl+Win`）、錄音裝置下拉選單、`試咪` 按鈕與音量條／狀態。
   - 撳「下一步 →」時**立即儲存** `hotkey` 同 `recording.device` 至 `config_store`，確保下一步試講用到新設定。
4. **操作教學＋試講＋完成**
   - 動態顯示當前已設定熱鍵（例如 `Ctrl+Win`）嘅 3 項操作：
     - 按住熱鍵講嘢 → 放開自動貼上
     - 雙擊熱鍵鎖定模式（免按住，再撳停止）
     - 右下角系統匣（Tray）可開「設定」、暫停錄音、睇 Debug Log、退出
   - 可選「喺度試講」單行／多行文字框（用戶 click 入去按熱鍵即可即場見結果；若未裝模型就提示先下載）。
   - 「開機自啟動」Switch（預設 `false`）。
   - 撳「完成」：套用 `start_at_login`（via `autostart.py`）、寫入 `general.start_at_login` 同 `general.onboarding_completed = true`，關閉視窗並通知 Bubble「準備就緒」。

### 3. `v1.0.0` 免安裝版發佈
- 更新根目錄 `README.md`（免安裝版下載、首次導覽流程、環境需求、SmartScreen 提示、解壓目錄提醒、開發者 build 方式）。
- 按需為 `packaging/build.py` 支援更高 ZIP 壓縮率（例如 `--compresslevel`，預設保留或 release 用 `6`），實測喺 repo 外 `--distpath` build 出 `WhisperTrad-v1.0.0-win64-portable.zip`。
- 確認 `verify_bundle.py` 全過、ZIP 嚴格 `< 2 GB`、產生 `SHA256SUMS.txt`、手動冒煙測試後推 `v1.0.0` GitHub Release。

## 切分（Issues）
1. `01-onboarding-flag-and-defaults.md` — 設定旗標、`build.py` 預設值與測試
2. `02-onboarding-wizard-ui-and-flow.md` — 4 步 `OnboardingWizard` 實作與 GUI 測試
3. `03-startup-trigger-and-warmup-hook.md` — 啟動自動觸發、GUI 佇列、背景 warmup callback 與測試
4. `04-readme-and-v1-release-prep.md` — `README.md` 更新、repo 外打包、`SHA256SUMS.txt` 與 `v1.0.0` Release

## 風險與防護
- **離線／慢網卡死**：第 2 步鎖「下一步」，但「稍後再設定（略過導覽）」同 `X` 永遠可用且會寫 `onboarding_completed = true`。
- **GUI thread 安全**：必須跟 `SettingsWindow` 一樣喺 `settings_gui.serve` 嘅專用 Qt thread 建立，共用單視窗鎖；關閉時清理 `_open_windows`。
- **重用 `_ModelManagerPage` 唔破壞現有測試**：切出一個明確嘅 host adapter / 介面（例如 `cfg`, `_store`, `_apply_tokens`, `on_model_installed`），保留 `SettingsWindow` 既有屬性名與行為。
- **2 GB GitHub Asset 上限**：打包後先量度實際大細；若 `compresslevel=1` 貼近或超 2 GB，先調高壓縮等級再重包。
