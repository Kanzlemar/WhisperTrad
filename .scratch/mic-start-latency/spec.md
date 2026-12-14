# Spec — 咪高峰開啟延遲：量度、非同步 open、待命模式

Status: ready-for-agent

## Problem Statement

隔一段時間冇用，再撳 Ctrl+Win 叫 WhisperTrad 出嚟，要等大約 10 秒才見到
黃色 icon 彈出表示正在錄音。呢 10 秒係真延遲：頭 10 秒講嘅嘢完全冇入到
轉錄，唔止係 icon 遲出。

延遲係固定 ~10 秒（idle 幾分鐘定幾個鐘都係咁上下），只有錄音路徑慢
（托盤選單、設定視窗都係即刻彈），dev 同打包版都會中。鍵盤本身冇卡住。

根因未證實，但有明確結構事實：

- 黃色 icon 要等 `session.recording` 變 True 才出，而嗰個 flag 係喺
  **完全同步、喺 keyboard hook thread 上** 嘅 `Recorder.start()` 返嚟之後
  才設。所以「icon 遲 10 秒」≡「open stream 遲 10 秒」≡「頭 10 秒冇 audio」。
- 每次 dictation 都付全費：`Recorder.stop()` 每次都關 stream，
  `Recorder.start()` 每次都重開，中間**冇任何 warm/keep 邏輯**（app 完全
  冇 idle 代碼）。
- 每次 start 都一定行 ladder 嘅失敗分支：要求 16 kHz → 必然失敗 →
  再 query 一次 device → 開 native 48 kHz → 喺 process 內 resample。
  即係每次 3 次 device enumeration + 2 次 `Pa_OpenStream` + 1 次
  `Pa_StartStream`，全部喺 hook thread 上同步做。
- 用嘅係 USB webcam 嘅 mic（Logi C270），一個 idle 會 suspend 嘅 endpoint；
  而且係本機**唯一**一支 mic。

未量度嘅原因：`app.log` 只有秒級 timestamp，而且 keydown 到 `REC_START`
之間完全冇 instrumentation，所以現有 log 根本證明唔到 10 秒坐喺邊一段。

## Solution

分三層解決，而且第一層係「先量度才修」：

1. **誠實 + 可量度**：log 全面毫秒級，keydown → audio ready 全程分段計時；
   tray 加一個一次性「咪高峰診斷」，逐個 host API 量 C270 idle 後嘅 open
   時間。呢個令「10 秒坐喺邊」由猜測變成事實。
2. **唔再阻塞**：把 open stream 搬離 keyboard hook thread。hook 只做決策，
   即刻返；咪高峰喺背景開，開好就通知。開得慢有誠實嘅「開啟咪高峰…」
   狀態，唔會再出現「假 hold」而產生空轉錄。ladder 學識 device 嘅可用
   採樣率並記住，之後每次只開一次 stream。
3. **待命模式（條件性）**：如果量度證實 10 秒真係 USB endpoint 由睡眠
   喚醒嘅物理成本，提供一個**用戶主動開**嘅待命模式：保持一條低成本
   stream，令第一次撳都快。預設關、閒置 10 分鐘自動熄、mic 燈只會喺
   用戶自己開咗之後亮。

結果：待命時撳 Ctrl+Win 到開始收音 ≤0.5 秒；非待命時保證誠實、無額外
延遲、無假 hold、無空轉錄，而且量度得出嘅剩餘延遲有明確歸因。

## User Stories

1. As a user, I want the yellow recording icon to appear within 0.5 s of
   pressing Ctrl+Win while standby is armed, so that dictation feels instant.
2. As a user, I want the first words I speak after pressing Ctrl+Win to be
   captured, so that I never have to repeat myself.
3. As a user, I want to see an honest "開啟咪高峰…" state when the mic is
   still opening, so that I know the app heard me instead of thinking it is
   dead.
4. As a user, I want that "開啟咪高峰…" state to appear only when the open is
   actually slow, so that a deliberate quick tap does not flash a mic.
5. As a user, I want pressing and releasing during a slow open to be treated
   as a stray tap, so that I never get an empty transcription.
6. As a user, I want an explicit error when a dictation produced no audio, so
   that silence is never delivered as success.
7. As a user, I want the keyboard to stay responsive while the mic opens, so
   that I can keep typing in the target window.
8. As a user, I want the hotkey to keep working even if one open is
   pathologically slow, so that I do not have to restart the app.
9. As a user, I want a tray switch to arm standby, so that I can trade the
   mic-in-use indicator for instant starts when I choose to.
10. As a user, I want standby to be off by default, so that the mic indicator
    is not lit unless I asked for it.
11. As a user, I want standby to disarm itself after 10 minutes of no
    dictation, so that forgetting to turn it off does not leave the mic
    indicator on forever.
12. As a user, I want the tray menu to show whether standby is armed, so that
    I can tell at a glance which mode I am in.
13. As a user, I want pausing dictation to also drop any standby stream, so
    that "暫停錄音" really means the mic is released.
14. As a user, I want audio captured before the press (the pre-roll ring
    buffer) to be discarded, so that standby never delivers audio from before
    I pressed the hotkey.
15. As a user, I want standby to keep the same device and sample rate
    settings, so that arming it does not silently change which mic I use.
16. As a user, I want the log to carry millisecond timestamps, so that bug
    reports about latency are actually diagnosable.
17. As a user, I want the log to rotate keeping one previous file, so that it
    does not grow across many app versions and become unreadable.
18. As a user, I want a tray action that measures each host API's open time
    for my mic, so that we can find a faster path without guessing.
19. As a user, I want that diagnostic to be a one-shot action, so that it
    never runs during normal dictation.
20. As a user, I want the app to log which rate and host API it actually
    opened, so that I can verify the ladder learned the right thing.
21. As a user, I want repeated dictations to be as fast as the first one, so
    that the cost of learning a device is paid once, not every time.
22. As a developer, I want every latency segment between keydown and audio
    ready logged, so that the 10 s can be attributed without guesswork.
23. As a developer, I want the open path to live behind one seam, so that the
    dictation flow and the settings mic test cannot drift apart.
24. As a developer, I want the capture ladder's contract pinned by tests, so
    that changing it cannot silently break the mic test.
25. As a developer, I want the session lifecycle to have explicit states, so
    that "opening" is not indistinguishable from "recording".
26. As a developer, I want a hook-duration watchdog, so that a future
    regression that blocks the hook is caught loudly instead of silently
    killing the hotkey.
27. As a developer, I want a failing test before each change, so that the
    seam changes are provably behaviour-preserving where they should be.
28. As a future maintainer, I want the three decisions that reversed earlier
    ones recorded as ADRs, so that nobody "fixes" them back.

## Implementation Decisions

- **量度先行（spike）**：加毫秒 timestamp 到共用嘅 log helper（永久保留，
  唔係臨時 patch）。分段計時點：hook 收到 keydown、`handle_event` 進出、
  device resolve 前後、`query_devices` 前後、open@requested 前後、
  query native rate 前後、open@native 前後、`stream.start()` 前後、
  第一次 bubble paint。每段以單調鐘毫秒記錄。
- **判讀標準**：idle ≥15 分鐘後至少 3 次發作，按 >70% 分段歸因才叫證實。
  一次可能係偶發。
- **Host API 一次性診斷**：tray 加一個動作，對已設定嘅 device 逐個
  host API（MME / DirectSound / WASAPI / WDM-KS）量 idle 後 open 時間，
  結果寫 log 並顯示喺 bubble。唔喺正常 dictation 路徑上跑。
- **Log rotation**：開檔時若 `app.log` 超過門檻，改名為 `app.log.1`
  （覆蓋舊嘅），保持「一份現行 + 一份上一版」。
- **Session 生命週期狀態機**：`IDLE | OPENING | RECORDING`，另加
  `busy`（轉錄中）。`start()` 改為 `start_async(on_ready)`：即刻進入
  `OPENING` 並返，背景 worker 開 stream，成功才轉 `RECORDING` 並回呼。
  `release()`／`stop_and_deliver()` 喺 `OPENING` 狀態時唔會產生假 hold：
  直接 discard 並出誠實 error。`recording` 對外語義維持「真係收緊音」。
- **300 ms gate 保留，新增 OPENING 狀態**：黃色（recording）仍然要 press
  過 300 ms 才出，維持「stray press 唔閃 mic」。但若 300 ms 後仍未
  ready，改出「開啟咪高峰…」狀態（同 recording 唔同色），ready 才轉黃。
- **Ladder 改為「學一次，之後直開」**：device resolve 一次過取得
  index 同 native rate（唔再重複 enumeration），記住「呢個 device 用邊個
  採樣率開得成功」，之後每次直接用已知可用嘅 rate 開**一次** stream。
  失敗階梯保留（requested → native → 系統預設），但只喺第一次或 device
  改變時行。呢個改動會推翻現時「native fallback 一定開兩次 InputStream」
  嘅 pinned test，屬刻意契約變更（見 ADR-0006）。
- **Hook 只做決策**：hook callback 唔再做任何 I/O；open 交去 worker。
  另加 watchdog：callback 停留超過 2 秒就 log 並出 warning bubble
  （防將來有人再喺 hook 路徑加工作，亦因為 Windows 會靜靜拔掉過慢嘅
  low-level hook）。
- **待命模式（Armed standby，條件性）**：tray toggle，預設關；開啟後
  `Recorder` 保持一條低成本 input stream 並寫入 ring buffer；撳熱鍵時
  即刻切到 `RECORDING` 並**丟棄** pre-roll（ring buffer 內容），令交付嘅
  audio 由 keydown 起計。閒置 10 分鐘自動 disarm；`暫停錄音` 亦 disarm。
  tray 選單以 checkmark 顯示狀態。
- **條件性範圍**：待命模式只在量度證實「10 秒坐喺 device 喚醒」時才做。
  若歸因落喺 ladder 或 enumeration，待命模式唔需要，spec 相應收窄。
- **唔用第二個 capture owner**：所有 open/armed 行為都經同一個 capture
  seam（`open_capture` 家族），唔新增第二個「warm stream」擁有者，
  以免同 settings 咪高峰測試分叉。
  - 例外（已接受）：咪高峰診斷要逐個 host API 量**原始** open 時間，所以
    佢用同一個 `InputStream` 工廠自己開 stream，唔經 `open_capture` 階梯；
    佢唔寫 learn-once cache，亦唔會喺 dictation 路徑上跑。
- **唔改互動模型**：仍然係「撳一次開始、再撳一次停」，唔改成 pure toggle。

## Testing Decisions

- 好嘅 test 只驗外部行為：open 咗幾次 stream、回傳嘅 rate、
  session 對外狀態同交付內容、log 有無出現指定欄位；唔驗私有欄位或
  internal call order 以外嘅實作細節。
- 三個 seam，全部係既有嘅，唔新增：
  1. **capture ladder**（`open_capture` 家族）—— 以注入嘅
     `open_stream` / `query_devices` 假件斷言「成功路徑只開一次」、
     「第一次行階梯、第二次直開」、「device 改變後重學」。
  2. **session 生命週期** —— 以注入嘅 recorder 假件斷言
     `OPENING → RECORDING`、`OPENING` 中 release 會 discard 且出 error、
     唔會交付空 audio。
  3. **controller 手勢 + 狀態** —— 以可注入嘅 clock/timer 斷言
     300 ms gate 不變、慢 open 時出「開啟咪高峰…」、ready 後轉 recording。
- 待命模式以注入嘅 clock 斷言 10 分鐘自動 disarm、pause 會 disarm、
  pre-roll 被丟棄。
- **修正（2026-12-15）**：原稿寫「native fallback 次數 2 → 1、全 fallback
  3 → 2」。實作落地面對嘅事實係冷啟動第一次**必然**要行完整階梯（未學到
  rate，冇嘢可以直開），所以既有 pinned 次數斷言 **2 / 3 維持不變**；
  新契約只係「由第二次 press 起只開一次 stream、零 re-enumeration」，另加
  test 釘住。ADR-0006 Consequences 已同步。
- Prior art：`OpenCaptureTest`、`RecorderNativeRateFallbackTest`、
  `StartStopTest`、`PipelineTest`、`GestureTimingTest`、
  `MicTestChoreographyTest`（settings 咪高峰測試共用同一 ladder）、
  `LoggingSeamsTest`（log 內容斷言）。

## Out of Scope

- 換咪高峰或改 Windows 裝置電源／USB selective suspend 設定（會以文件
  形式建議，但唔喺 app 內自動改）。
- 改成 pure toggle 互動模型。
- 喚醒詞（wake word）／常駐語音偵測。
- 轉錄速度、模型預載時間、交付（貼上／打字）路徑。
- 自動調整 blocksize、WASAPI exclusive mode 等進階 audio tuning
  （除非診斷結果指向 WASAPI engine，另開 spec）。

## Further Notes

**條件性結論，必須寫明：** ≤0.5 秒嘅目標只在待命模式開啟時成立。因為
C270 係本機唯一 mic、而用戶唔接受 mic 燈無故長著，非待命狀態下若真係
USB endpoint 由睡眠喚醒，user-mode 冇手段可以加速。呢個係物理限制，
唔係未做完嘅工作。

**量度可能推翻待命模式嘅必要性**，四個分支：

- 食喺 open@requested → 我們自己嘅 ladder 造成 → 待命模式唔需要
- 食喺 `query_devices` → cache 就夠 → 待命模式唔需要
- 食喺 `stream.start()` → WASAPI engine → 試 host API／blocksize，另開 spec
- 食喺 open@native 而某個 host API 明顯快 → 新增「per-device host API
  偏好」，仍可能唔需要待命模式

所以 ticket 03 標記為 conditional：只有量度證實 device 喚醒才實作。

**既有約束**：300 ms gate 係 `.scratch/hotkey-gestures/issues/02` 嘅刻意
決定，並由 `GestureTimingTest` 釘住；capture ladder 嘅單一擁有者係
`.scratch/architecture-deepening-2/issues/05` 嘅決定，並由
`OpenCaptureTest` 釘住。兩者今次都要改，所以各自記一條 ADR。
