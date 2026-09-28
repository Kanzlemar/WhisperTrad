# Build stall 診斷記錄

日期：2026-09-28
狀態：**根因已定位並已修復**（2026-09-29，commit `271dae6`）

## ⚠️ 已被推翻：真正嘅 build 失敗唔係 isolated deadlock

下面「根因」一節講嘅 `isolated/_parent.py` `call()` 冇 timeout 導致無限 hang
**唔係**用戶見到嘅「build 唔 build 到」。2026-09-29 重跑證實：build 完整行完
（PyInstaller `Build complete!` @ 1217s，COLLECT 寫出 15,140 個檔 / 7 GB），
之後先喺**最後一步** `build_stamp.write_stamp()` 死掉：

```
PermissionError: [Errno 13] Permission denied: 'D:\...\dist\WhisperTrad'
```

即係 `packaging/build.py` 傳咗**資料夾**入去做 `open(path, "w")`。已修復
（見下）。原本 log 停喺 speechbrain 之後、CPU 燒唔停嘅形態，係 COLLECT 複製
萬幾個檔案落磁碟期間嘅正常慢速 + 舊的 `isolated` 診斷誤判。

## 真正根因（已修）

`packaging/build.py` 呼叫 `build_stamp.write_stamp(out, ...)`，`out` 係 bundle
**目錄** `dist/WhisperTrad`，而 `write_stamp` 內部做 `open(path, "w")` → Windows
`PermissionError [Errno 13]`。build 死喺 20 分鐘之後、最後一行。

**點解舊 test 捉唔到**：`test_build_stamp.py` 全部只傳完整**檔案**路徑，
冇任何 seam 覆蓋真實 caller 依賴嘅「目錄 vs 檔案」contract。呢個係
**seam 缺口**，唔係「漏寫 test」。

**修復**：
- `_stamp_path()` 將目錄目標正規化做 `<dir>/build.json`
- `STAMP_FILENAME` 單一常數，並由 test 釘住 `paths.build_stamp_file()` 一致
  （名稱一旦 drift，app 會靜靜 log "dev run"）

## 快速驗證（唔使 20 分鐘 build）

```
.venv\Scripts\python.exe -m unittest test_build_stamp
.venv\Scripts\python.exe -m unittest discover -p "test_*.py"     # 409 tests OK
.venv\Scripts\python.exe packaging\verify_bundle.py --dist-dir dist\WhisperTrad
```

`.scratch/no-bundled-models/preflight.py` 係本次新增嘅 **Phase 1 快速回饋迴圈**：
單獨跑 `WhisperTrad.spec` 入面全部 `collect_all()` / `collect_data_files()`，
約 2 分鐘捉到收集階段嘅失敗（排除咗 spec 本身嘅問題）。千祈唔好再靠
20 分鐘嘅 full build 去捉早期錯誤。

---
---

## 以下為 2026-09-28 嘅舊診斷（已推翻，僅作歷史記錄）

## 症狀

`py -3.10 packaging/build.py` 過去會喺 10 分鐘內完成，而家 stall：
- log 停喺第 972 行（`speechbrain` quirks 之後），之後**零增長**
- Analysis 進程（PID 34204）燒咗 **16792 秒 CPU**，工作集跌到 **34MB**
- 進程永不退出

## 已排除的假設（全部經實測，非推理）

| 假設 | 實測方法 | 結果 |
|---|---|---|
| hf-xet cache 權限 | `Set-Content D:\hf-cache\xet\logs\probe.txt` | 確實「存取被拒」，但改用可寫 `HF_HOME` 後 xet log 正常（419 bytes、2 行、冇 error），**build 照樣 stall** → 非成因 |
| 個別 import 慢 | 逐個 import 計時 | 全部正常：torch 2.1s、transformers 1.4s、faster_whisper 5.2s、speechbrain 3.1s、funasr 24.9s、`whispertrad` 0.0s |
| transformers `collect_all`（2548 hiddenimports） | `lean_vs_full.py` 差分 | lean 版（hidden=550）**一樣 stall** → 唔係成因 |
| pyc 編譯慢 | `compile_scan.py` 掃 7467 個 .py | 全部 36.5 秒完成，**冇一個 >20s** → 唔係成因 |
| huggingface 網絡請求 | `hub_offline.py`（`HF_HUB_OFFLINE=1`） | online 72.0s → offline 30.5s。**有影響但唔足以解釋 4.7 小時** |
| torch 1860 hiddenimports | `torch_replay.py` | 全部 1860 個 7.8 秒完成 → 唔係成因 |
| 磁碟 / 記憶體不足 | 進程記憶體正常 1.7GB → 34MB | 唔係成因 |

## 根因

`build_main.py:653` 印出 `INFO: Looking for dynamic libraries` 之後，PyInstaller 進入
「dynamic library 搜尋」階段，透過 `PyInstaller/isolated/_parent.py` fork 一個 isolated
子進程，用 `import_library()` 對**每個 collected package** 做 `__import__(package)`。

**`isolated/_parent.py` 的 `call()` 完全冇 timeout**：

```python
# _parent.py:316-319
try:
    ok, output = loads(b64decode(self._read_handle.readline()))
except (EOFError, BrokenPipeError):
    ...
```

`readline()` 會**無限期阻塞**，直到 isolated 子進程吐出一行 base64 編碼嘅回應。
`Python.__exit__` 有 5 秒 timeout（處理 shutdown），但 `call()` 冇。

**推論**：父進程（就係我監測到燒 16792s CPU、34MB 工作集嗰個 PID 34204）永久阻塞喺
呢個 `readline()`。記憶體咁細 + CPU 咁高嘅組合，正正符合「阻塞喺 pipe read 期間被
GC / pipe 相關迴圈消耗」—— 而唔係任何單一 import 或編譯步驟。

注意 `_parent.py:340-342` 嘅註釋正好講緊呢類 deadlock：
> Flushing is very important. Without it, the data is not sent but forever sits
> in a buffer so that the child is forever waiting for its data and the parent
> in turn is forever waiting for the child's response.

**為何係最近先出現**：isolated 子進程 `__import__` 某個 package 時卡住（可能係
transformers / funasr 某個 module 嘅 import side-effect 觸發咗慢操作）。我未能再收窄
係邊個 module，因為標準庫取樣跨唔到 fork 邊界，而 `py-spy` 喺呢個環境裝唔到
（`pip install py-spy` 完全靜默 timeout，連 "Collecting" 都冇）。

## 重現方法

`.scratch/no-bundled-models/analysis_stages.py` —— 6 分鐘內穩定重現 stall 形態：
datas=11204 / bins=42 / hidden=547，Analysis 進入後記憶體由 1013MB 跌到 32MB
但唔返回。

## 未解決

1. isolated 子進程卡喺邊個 module（`py-spy` 裝唔上，需要管理員權限或離線 wheel）
2. 修復方案（二選一，未執行）：
   - **monkeypatch** `isolated._parent.Python.call` 加 timeout，令 build fail fast
     而唔係無限 hang
   - **縮細 spec 嘅 collected package 集合**，減少要 `__import__` 嘅數量
3. 修復後需要重跑完整 build 驗證 `dist/WhisperTrad/` 冇 bundled models

## 相關檔案

- `dll_scan.py` — 重播 3120 個 funasr/transformers hiddenimports（72s，證明唔係 import 慢）
- `torch_replay.py` — 重播 torch 1860 hiddenimports（7.8s）
- `lean_vs_full.py` — collect_all vs 最小 import 集差分
- `compile_scan.py` — 全 site-packages pyc 編譯掃描
- `hub_offline.py` — huggingface 離線對照
- `build_debug.py` — 用 `--log-level DEBUG` 跑真 build，log 顯示 stall 喺
  `Looking for dynamic libraries` 之後
