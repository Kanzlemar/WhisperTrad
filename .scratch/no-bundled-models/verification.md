# 便攜 bundle 唔捆任何模型 — 驗證記錄

日期：2026-08-21（實作）/ 2026-08-27（驗證）

## 目標

Build 出嚟嘅 `dist/WhisperTrad/` **唔包任何 model checkpoint**；用戶喺
app 內 Settings → 模型管理 自行下載，並且**證實下載頁真係 work**。

## 已做（code）

| 檔案 | 改動 |
|---|---|
| `packaging/build.py` | 刪走 `_copy_models` 同 sensevoice snapshot 檢查；`settings.json` default preset 改 `sensevoice`；build 完自動跑 verify |
| `packaging/verify_bundle.py` | 新增防回歸斷言：`_internal/model` 唔准有 checkpoint |
| `packaging/WhisperTrad.spec` | 註釋更新（spec 本身從來冇 model entry） |
| `model_resolution.py` | `DEFAULT_PRESET="sensevoice"`、`BUNDLED_IDS=()`；**修復 `installed_preset_options` 過濾 catalog ids 嘅 bug**（frozen dropdown 曾經會變空） |
| `model_manager.py` | `adopt_builtins` 縮做清理 legacy `builtin:true` phantom rows；刪除規則只剩 active-preset guard |
| `settings.py` | 新 seam `has_local_model(cfg)`（`auto` 都要本地 checkpoint） |
| `whispertrad.py` | warmup 失敗時，若無任何本地模型 → 通知「未有模型 · 去設定 → 模型管理下載」而唔係誤導嘅「模型預載失敗」 |
| `transcriber.py` | frozen 缺 sensevoice 嘅錯誤訊息改成指引去模型管理頁 |
| docs | ADR-0005 + 更新 SPEC-portable-exe / SPEC-model-manager / packaging README |

## 測試（257 個 unit test 全綠）

- `test_model_manager`：registry 開局空、legacy builtin 條目被清、最後一個模型刪得
- `test_model_resolution` / `test_settings`：`BUNDLED_IDS == ()`、frozen dropdown
  只列 installed、下載咗 catalog model（`installed:whisper-tiny`）揀得到
- `test_whispertrad`：無模型 → 「模型管理」提示；有模型但 load 爆 → 「預載失敗」+ traceback

## 真實下載驗證（`real_download_check.py`）

完全行 GUI 路徑（SettingsWindow → 模型管理頁 → `_ModelInstall` worker thread +
Qt signals → `mm.install` → 真 `HuggingFaceHub` → registry → 磁碟），下載
`Systran/faster-whisper-tiny`（78.2MB CT2，無轉換）：

- fresh registry 空 / frozen dropdown 空 / `has_local_model=False` ✓
- row「未安裝」→ 進度 → 「已安裝」✓（9.5s）
- registry entry 正確（`engine=whisper`, `builtin=False`）✓
- 78.2MB CT2 落磁碟（`model.bin` 75.5MB + config + tokenizer）✓
- **frozen dropdown 出現 `installed:whisper-tiny`**（關鍵修復）✓
- `resolve` 指向磁碟、label「Faster Whisper Tiny (cuda float16 · local)」✓
- 重開 settings window 仍見到下載咗嘅模型 ✓
- 刪除（registry 清空 + 檔案移除）→ 重新下載安裝 ✓

結果：**REAL DOWNLOAD PIPELINE: PASS**
