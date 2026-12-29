# WhisperTrad — 離線語音聽寫 + 香港繁體口語轉換

Windows 11 用嘅離線語音輸入工具，支援 **粵語 / 普通話 / 英文 / 日文 / 韓文**，
預設用 **Ctrl + Win** 做熱鍵：講完自動辨識、轉做香港繁體口語並貼入目前打字焦點視窗，
並附帶浮動狀態泡泡（Bubble）顯示錄音／轉錄／完成狀態。

---

## 快速開始（Slim 免安裝版，一般用戶推薦）

### 1. 系統需求
- **Windows 11 64-bit**
- **NVIDIA GPU（可選）**＋最新 CUDA 相容驅動；冇 NVIDIA GPU 會自動安裝 CPU 輕量版引擎
- **硬碟空間**：首次起動最少 **2 GB**（只裝輕量 `core` 核心環境，約 150 MB）；之後揀模型時會按引擎同 GPU 狀態補裝對應依賴（CUDA 引擎約 2–4 GB、CPU 引擎約 0.2–0.5 GB，另加模型大小，建議整體預留 6–8 GB）
- 首次設定需要上網（完成後即可離線聽寫）

### 2. 下載與解壓（64.1 MB）
1. 前往 [GitHub Releases](https://github.com/kevinli8831/WhisperTrad/releases) 下載 `WhisperTrad-v1.1.0-win64-slim.zip`（可同時下載 `SHA256SUMS.txt` 校驗檔案完整性）。
2. 將整個 `WhisperTrad/` 資料夾解壓到**可寫目錄**（例如 `D:\Apps\WhisperTrad\` 或桌面）。
   - **唔好放喺 `Program Files`**：程式會將 `runtime/`、`settings.json`、`models/` 同 `app.log` 放喺 `WhisperTrad.exe` 隔離。
3. 雙擊 `WhisperTrad.exe` 啟動。
   - **SmartScreen 提示**：目前未附帶商業 Code Signing 證書，首次執行 Windows 可能彈出「Windows 已保護您的電腦」提示；確認檔案來自官方 Release 且 SHA-256 吻合後，可按「更多資訊 → 仍要執行」。

### 3. 首次啟動：ADR-0011 兩階段按需安裝＋新手導覽（毋須預裝 Python）
1. **階段一（首次起動）：只安裝輕量 `core` 核心環境（約 150 MB）**：
   - `WhisperTrad.exe` 內置官方 `uv.exe`，會打開安裝視窗，顯示磁碟檢查（門檻已降為 **2 GB**）、即時進度同日誌。
   - 按「開始安裝環境」後，會自動喺 `runtime/` 之內：下載獨立 Python 3.10 → 建立獨立環境 → 只安裝 `core` 核心環境（UI、Tray、音訊、OpenCC、Hugging Face Hub 等）→ 驗證關鍵模組。
   - 唔會再一次過下載 5.6 GB 嘅引擎依賴，好快就可以開到「新手導覽」；完成後會自動啟動 WhisperTrad，以後日常雙擊啟動會**即刻跳過**安裝視窗。
   - **由 `v1.0.0`（`schema: 1`）升級**：首次起動會自動補跑 `core` 驗證／升級，將 `runtime/runtime-ready.json` 升級到 `schema: 2`。
2. **階段二（揀模型下載）：按需補裝缺失引擎 profile**：
   - 喺「新手導覽」或「設定 → 模型」撳安裝模型時，程式會先按你所揀模型嘅引擎、係咪要 CT2 轉換，以及有冇 NVIDIA GPU（以 `nvidia-smi` 判斷）自動補裝缺失嘅 profile：`whisper-cuda` / `whisper-cpu` / `funasr-cuda` / `funasr-cpu` / `convert`。
   - **冇 NVIDIA GPU 會自動裝 CPU 輕量版**（`whisper-cpu` 或 `funasr-cpu`）；同一引擎只需補裝一次，日後切換去另一引擎先會再補裝對應缺失 profile。
   - 補裝成功先會下載模型；取消或失敗會即刻中止，唔會繼續下載模型 checkpoint。
3. **4 步新手導覽精靈**：
   - **歡迎＋環境檢查**：自動檢查顯卡名稱、VRAM 同 CUDA 狀態。
   - **下載模型**：顯示 GPU 建議與完整模型目錄（推薦 `sensevoice`，約 940 MB，覆蓋粵／普／英／日／韓；亦支援搜尋、進度／取消、刪除及自訂 Hugging Face repo）。下載前會自動補裝對應引擎組件；裝完會自動設為目前模型並喺背景預載；如暫時離線，可按「稍後再設定（略過導覽）」先離開。
   - **設定快捷鍵＋麥克風**：預設 `Ctrl + Win`，可即場改鍵、揀錄音裝置並按「試咪」睇音量表同回播；撳「下一步」即刻儲存。
   - **操作教學＋試講＋開機自啟動**：顯示你所設熱鍵嘅操作方式、提供「喺度試講」文字框同「開機自啟動」開關（預設關）。撳「完成」就正式就緒。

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

### 打包 Slim 啟動包（對外 Release 用，64.1 MB）
建議喺 **repo 外部** build，避免繼承 sandbox `Low Mandatory Level` ACL 觸發 Windows UIPI 攔截 Tray／熱鍵：

```powershell
py -3.10 packaging/build_slim.py `
  --distpath D:\build\WhisperTrad-slim-out `
  --workpath D:\build\WhisperTrad-slim-work `
  --zip D:\build\WhisperTrad-v1.1.0-win64-slim.zip `
  --compresslevel 6
```

- （註：舊有 `packaging/build.py` 全包離線版約 3.75 GB ZIP，保留作本機離線測試參考；詳見 [ADR-0010](docs/adr/0010-slim-uv-launcher-distribution.md)、[ADR-0011](docs/adr/0011-per-engine-runtime-profiles.md) 與 [packaging/README.md](packaging/README.md)。）
- `WisprTrad.cs`、`PressCtrlWin.cs`、`SendUnicode.cs` 為歷史／測試輔助工具，唔會打包入發佈包。

---

## 文件導覽
- 術語表：[docs/glossary.md](docs/glossary.md)
- 架構決策紀錄：[docs/adr/](docs/adr/)
- 打包細節：[packaging/README.md](packaging/README.md)
