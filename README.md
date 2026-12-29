# WhisperTrad — 離線語音聽寫 + 香港繁體口語轉換

Windows 11 用嘅離線語音輸入工具，支援 **粵語 / 普通話 / 英文 / 日文 / 韓文**，
預設用 **Ctrl + Win** 做熱鍵：講完自動辨識、轉做香港繁體口語並貼入目前打字焦點視窗，
並附帶浮動狀態泡泡（Bubble）顯示錄音／轉錄／完成狀態。

---

## 快速開始（免安裝版，一般用戶推薦）

### 1. 系統需求
- **Windows 11 64-bit**
- **NVIDIA GPU** ＋ 最新 CUDA 相容驅動
- 首次下載模型需要連線（推薦首裝 `sensevoice`，約 940 MB，下載一次之後即可離線聽寫）

### 2. 下載與解壓
1. 前往 [GitHub Releases](https://github.com/kevinli8831/WhisperTrad/releases) 下載 `WhisperTrad-v1.0.0-win64-portable.zip`（可同時下載 `SHA256SUMS.txt` 校驗檔案完整性）。
2. 將整個 `WhisperTrad/` 資料夾解壓到**可寫目錄**（例如 `D:\Apps\WhisperTrad\` 或桌面）。
   - **唔好放喺 `Program Files`**：程式會將 `settings.json`、`models/` 同 `app.log` 放喺 `WhisperTrad.exe` 隔離。
3. 雙擊 `WhisperTrad.exe` 啟動。
   - **SmartScreen 提示**：目前免安裝版未附帶商業 Code Signing 證書，首次執行 Windows 可能彈出「Windows 已保護您的電腦」提示；確認檔案來自官方 Release 且 SHA-256 吻合後，可按「更多資訊 → 仍要執行」。

### 3. 首次啟動：4 步新手導覽
免安裝版**唔預載模型**（見 [ADR-0005](docs/adr/0005-bundle-ships-no-models.md)）。首次啟動會自動打開「新手導覽」精靈：

1. **歡迎＋環境檢查**：自動檢查顯卡名稱、VRAM 同 CUDA 狀態。
2. **下載模型**：顯示 GPU 建議與完整模型目錄（支援搜尋、進度／取消、刪除及自訂 Hugging Face repo）。裝完會自動設為目前模型並喺背景預載；如暫時離線，可按「稍後再設定（略過導覽）」先離開。
3. **設定快捷鍵＋麥克風**：預設 `Ctrl + Win`，可即場改鍵、揀錄音裝置並按「試咪」睇音量表同回播；撳「下一步」即刻儲存。
4. **操作教學＋試講＋開機自啟動**：顯示你所設熱鍵嘅操作方式、提供「喺度試講」文字框同「開機自啟動」開關（預設關）。撳「完成」就正式就緒。

> 完成、略過或關閉導覽後唔會再自動彈出；日後要改任何設定，請由右下角系統匣（Tray）打開「設定」。

---

## 日常使用

- **按住聽寫**：按住 **Ctrl + Win** 講嘢 → 放開自動辨識並貼入目前游標視窗（預設貼上，可喺設定改為逐字打字）。
- **鎖定聽寫**：雙擊 **Ctrl + Win** 鎖定模式（免按住），講完再撳一下停止。
- **系統匣（Tray）選單**：設定、暫停／恢復錄音、開啟 Debug Log、咪高峰診斷、退出。
- **設定控制中心**：包含 **聽寫**、**錄音**、**模型**（GPU 分析、模型建議、模型管理）、**外觀**（主題、accent 色、開機自啟動）四個分頁。

---

## 開發者：由源碼執行、測試與打包

### 執行測試與靜態檢查
```powershell
.venv\Scripts\python.exe -m unittest discover -p "test_*.py"
.venv\Scripts\python.exe tools/check.py
```

### 打包免安裝版（Portable ZIP）
建議喺 **repo 外部** build，避免繼承 sandbox `Low Mandatory Level` ACL 觸發 Windows UIPI 攔截 Tray／熱鍵（詳見 [packaging/README.md](packaging/README.md)）：

```powershell
py -3.10 packaging/build.py `
  --distpath D:\build\WhisperTrad-out `
  --workpath D:\build\WhisperTrad-work `
  --zip D:\build\WhisperTrad-v1.0.0-win64-portable.zip `
  --compresslevel 6
```

- 打包完成會自動寫入 `settings.json`（含 `general.onboarding_completed: false`）、`build.json`，並執行 `packaging/verify_bundle.py` 驗證資源與「零預載模型」契約。
- 產出 ZIP 前會拒絕打包含有 `models/` 或 `app.log` 嘅目錄。
- 註：`WisprTrad.cs`、`PressCtrlWin.cs`、`SendUnicode.cs` 為歷史／測試輔助工具，唔會打包入免安裝版。

---

## 文件導覽
- 術語表：[docs/glossary.md](docs/glossary.md)
- 架構決策紀錄：[docs/adr/](docs/adr/)
- 打包細節：[packaging/README.md](packaging/README.md)
