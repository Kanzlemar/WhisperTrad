# ADR-0009 — 首次啟動「新手導覽」精靈與獨立完成旗標

- Status: Accepted
- Date: 2026-12-29

## Context

跟 ADR-0005，WhisperTrad 免安裝版（`v1.0.0`）唔捆任何模型 checkpoint。
新用戶首次雙擊 `WhisperTrad.exe` 之後，除咗見系統匣（Tray）同幾秒嘅
「未有模型 · 去設定 → 模型管理下載」Bubble 提示，冇任何主動引導：
佢未必知要自己去「模型管理」下載模型、未必知預設熱鍵係 `Ctrl+Win`、
亦未必知點按住講同雙擊鎖定。

同時，`packaging/build.py` 會預先寫入一個預設 `settings.json`，所以
「`settings.json` 唔存在」呢個條件喺免安裝版永遠唔會成立。而如果純粹靠
`not has_local_model(cfg)` 判斷自動彈出，一旦用戶暫時唔裝模型或者日後
刪走最後一個模型，每次開機都會被迫彈精靈。

## Decision

1. **獨立旗標 `general.onboarding_completed`**（bool，預設 `false`）：
   - 啟動時只有 `not general.onboarding_completed` 先會自動打開新手導覽。
   - **唔做隱性遷移**：唔會因為 `model.installed` 非空而自動推斷為 `true`。
   - `packaging/build.py` 嘅免安裝預設 `SETTINGS` 明確寫入
     `"onboarding_completed": false`。
2. **獨立 4 步「新手導覽」視窗（Setup Wizard）**：
   - 跑喺現有 settings GUI 專用 thread（single-instance，唔同 `SettingsWindow` 撞）。
   - 重用現有 `_PALETTE` tokens、GPU 分析、完整 `_ModelManagerPage` 核心
     （含搜尋同自訂 repo）、`HotkeyCapture`、錄音裝置／`試咪` 同 `autostart`。
   - 4 步：歡迎＋環境檢查 → 下載模型 → 設定快捷鍵＋試咪 → 操作教學＋可選試講＋
     開機自啟動（預設關）。
3. **第 2 步「下一步」強制 gate ＋ 保留逃生口**：
   - 第 2 步未有本地可用模型時，「下一步」停用（灰掣提示先裝模型）；
   - 但保留「稍後再設定（略過導覽）」按鈕同右上角 `X` 關閉，免致離線或慢網用戶
     被困死。主動略過、關閉或按下第 4 步「完成」，一律設
     `general.onboarding_completed = true`。
4. **即存即預熱**：
   - 第 2 步模型安裝完成後即設為 active preset 並觸發背景預載（warmup）；
   - 第 3 步撳「下一步」即寫入 `hotkey` 同 `recording.device` 至 `config_store`，
     令第 4 步嘅「喺度試講」直接用到新下載模型同新熱鍵。
5. **唔另加重開入口**：
   - 維持系統匣 Tray 選單原有 5 項，亦唔喺 `SettingsWindow` 頁腳加連結；
     完成導覽後，所有設定統一喺「設定」控制中心調整。

## Considered Options

- **用 `settings.json` 唔存在判斷首次啟動**（拒）：免安裝版預寫 `settings.json`，永遠唔觸發。
- **每次 `not has_local_model(cfg)` 就自動彈**（拒）：懲罰故意略過或暫時刪走模型嘅用戶。
- **根據 `model.installed` 非空暗推斷 `onboarding_completed = true`**（拒）：引入隱性遷移魔法，行為唔直覺；舊環境只需手動略過一次或設 `true`。
- **直接開 `SettingsWindow` 加頂部導覽橫幅**（拒）：控制中心 4 個分頁資訊密度高，新手易迷失。
- **Tray 選單加「新手導覽」重開項目**（拒）：用戶決定保持 Tray 簡潔，日後一律經「設定」控制中心調整。
- **第 2 步唔鎖「下一步」**（拒）：用戶選擇優先確保「行完導覽就一定即用得」，同時靠「略過導覽／X」兜底離線場景。

## Consequences

- `settings.py` 增加 `general.onboarding_completed` 預設與驗證，並提供 helper 讀取（`onboarding_completed(cfg)`）。
- `settings_gui.py` 新增 `OnboardingWizard`，需要小心重用 `_ModelManagerPage`／`HotkeyCapture`／試咪而不破壞現有 `SettingsWindow` seam 同 tests。
- `whispertrad.py` 啟動流程喺 Tray 建立後檢查旗標，若為 `false` 就經 `_settings_gui_reqs` 自動彈出精靈；並提供 warmup 觸發 callback 俾第 2 步下載完即預熱。
- 開發機現有 `settings.json` 升級後會見到一次導覽（撳一次略過或改 `true` 即可）。
- `v1.0.0` 免安裝版會等呢個導覽完成同實測後先打包發佈。
