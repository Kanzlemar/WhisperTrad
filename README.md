# WhisperTrad — 離線語音聽寫 + 繁中口語轉換

Windows 用嘅離線語音輸入工具,取代 Wispr Flow,支援 **英文 + 粵語**,
用 **Ctrl + Windows** 做熱鍵:一撳開始錄音、再撳停止、自動辨識、
轉做香港繁體口語並貼入而家個打字焦點視窗。

分兩個部分:

## 1. WhisperTrad(`whispertrad.py`)—— 主力離線聽打 app
- 純 Python,用 ctypes 裝 `WH_KEYBOARD_LL` 鍵盤 hook 偵測 **Ctrl+Win**
- 撳一次開始錄音,再撳一次停止 → 轉錄 → (中文就轉繁) → 貼上
- 用 `faster-whisper` + `ctranslate2`(CUDA, float16)跑本地 GPU
- 有一個細細隻、always-on-top、無邊框、圓角嘅浮動泡泡(`Bubble` class)
  顯示錄音/轉錄/貼上狀態,好似 Wispr Flow 個 popover

### 需求
- **Python 3.10**(faster-whisper / ctranslate2 需要)
- `pip install faster-whisper sounddevice numpy opencc nvidia-cublas-cu12 nvidia-cudnn-cu12`
- NVIDIA GPU + CUDA 驅動

### 設定
`whispertrad.py` 頂嘅常數可改:
- `PY310` -> Python 3.10 路徑
- hotkey(`VK_LWIN` / `VK_CONTROL`)-> 觸發快速鍵
- 模型(`small`)、語言處理、錄音裝置

## 2. `WisprTrad.cs / WisprTrad.exe` —— Wispr Flow 攔截 shim
Wispr Flow 嘅 Cantonese 模式會出**簡體**,而 Traditional 模式又會將口語變書面語。
呢個 C# shim 攔截 Wispr Flow 注入式嘅 **Ctrl+V**(帶 `LLKHF_INJECTED` flag),
即刻將剪貼簿由簡體轉香港繁體口語,再重新送出,做到「你講口語、出嚟係繁體」。
配合 `converter.py`(OpenCC `s2hk` + 自訂後置修正)做轉換。

## 3. `converter.py` —— OpenCC 轉換子進程
持久化跑喺 stdout/stdin pipe 上(4-byte length-framing),
收到文字就回香港繁體,用 OpenCC `s2hk` 轉換表,再修正留低嘅 `系→係`
(唔系→唔係、应该系→應該係 等)。

## 4. `voice_pipe.py` —— 語音引擎測試
`Recorder`(sounddevice)+ `WhisperTranscriber`(faster-whisper),
單獨測試語音引擎用。

## 5. `PressCtrlWin.cs` —— 測試工具
用 SendInput 模擬按 Ctrl+Win,用嚟自動測試熱鍵觸發。

## 環境
- Windows 11,RTX 3080 10GB
- Whisper 模型:`small`(GPU, float16)
- 錄音裝置:預設咪

## 用法
1. `python whispertrad.py`
2. 開記事本,click 入去
3. 按住 **Ctrl** → 撳一下 **Win** → 放開
4. 講嘢(英文或廣東話)
5. 再按住 **Ctrl** → 撳 **Win** 停止,文字自動貼入