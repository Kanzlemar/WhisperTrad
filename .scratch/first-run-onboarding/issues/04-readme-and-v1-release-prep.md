# 04 — 更新 `README.md`、打包 `v1.0.0` 免安裝版與發佈 Release

Status: done

> 註：實測全包免安裝版達 3.746 GB（超 GitHub Release 2 GB 單檔上限），已按 [ADR-0010](../../../docs/adr/0010-slim-uv-launcher-distribution.md) 改用 Slim `uv` 啟動包（`WhisperTrad-v1.0.0-win64-slim.zip`，64.08 MB）對外發佈 `v1.0.0`。
Blocked by: 02, 03

## 目標

完成新手導覽並通過全套測試後，更新文件、喺 repo 外打出乾淨嘅 `v1.0.0` 免安裝 ZIP（確認低於 GitHub 2 GB 限制），產生 `SHA256SUMS.txt`，並發佈 `v1.0.0` GitHub Release。

## 範圍
- 更新根目錄 `README.md`：
  - 免安裝版下載與使用步驟（解壓去可寫資料夾、雙擊 `WhisperTrad.exe`、首次新手導覽流程）
  - 系統需求（Windows 11 64-bit、NVIDIA GPU + CUDA 驅動）
  - 無預載模型說明（首次需上網下載）
  - SmartScreen 未簽章提示
  - 開發者本機執行與 `packaging/build.py` 打包指令
- 視實際大細調整 `packaging/build.py` 支援 `--compresslevel`（確保最終 ZIP `< 2 GB`），並補上相應 `test_build.py` 檢查
- 喺 repo 外執行打包（避開 sandbox Low Integrity ACL）：
  `py -3.10 packaging/build.py --distpath <outside> --workpath <outside-work> --zip <outside>\WhisperTrad-v1.0.0-win64-portable.zip`
- 確認 `verify_bundle.py` 通過、ZIP `< 2,147,483,648` bytes、內含 `WhisperTrad.exe` / `settings.json`（`onboarding_completed: false`）/ `build.json` 且無 `models/` 與 `app.log`
- 產生 `SHA256SUMS.txt`
- 用乾淨目錄實測雙擊啟動：確認自動彈出「新手導覽」→ 4 步順暢（下載模型、設定熱鍵、試咪、試講、完成）→ 重開唔再彈
- 確認實測 OK 後建立 Git tag `v1.0.0` 並發佈 GitHub Release（附 `WhisperTrad-v1.0.0-win64-portable.zip`、`SHA256SUMS.txt` 及中文 Release Notes）

## 完成標準
- Release 頁面可下載兩個資產且 SHA-256 吻合
- `README.md` 同實際 `v1.0.0` 行為一致
