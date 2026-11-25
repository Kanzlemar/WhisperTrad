# ADR-0008 — 待命模式:用戶主動開嘅 warm stream

- Status: Accepted (conditional — 只在量度證實 device 喚醒時實作)
- Date: 2026-11-25

## Context

用戶嘅 mic 係 Logi C270 HD WebCam,本機**唯一**一支,而且係一個 idle
會 suspend 嘅 USB audio endpoint。如果 10 秒延遲真係 endpoint 由睡眠
喚醒嘅物理成本,咁 user-mode 冇任何手段可以令第一次 open 變快 ——
除咗一件事:保持個 endpoint 唔睡。

但用戶明確拒絕「mic 燈一直亮」。呢個係硬 constraint,唔係審美偏好:
Windows 嘅麥克風使用中指示器係 endpoint 有 active capture stream 就會
著,冇 API 可以「開住但唔著燈」。

同時用戶要求 app 出街(通用),所以唔可以靠「改呢部機嘅 USB 電源設定」
做默認解法。

## Decision

提供一個**用戶主動開**嘅待命模式,而唔係默認 keep-warm:

- Tray 選單 toggle,預設**關**;選單以 checkmark 顯示當前狀態。
- Armed 期間,`Recorder` 保持一條低成本 input stream,audio 寫入
  ring buffer(固定長度,例如 1 秒)。
- 撳熱鍵時即刻切 `RECORDING`,並**丟棄** ring buffer 嘅 pre-roll ——
  交付嘅 audio 由 keydown 起計,唔會偷偷包含撳之前嘅聲。
- 閒置 10 分鐘自動 disarm;`暫停錄音`、退出 app 亦 disarm。
- 唔改 device/sample rate:沿用 settings 嘅裝置同採樣率。

Pre-roll 選擇「丟棄」而唔係「保留」,因為保留會令轉錄多咗用戶冇講嘅
內容,而且同「撳咗才開始」嘅心智模型衝突;待命模式嘅目的係消除 *開啟*
延遲,唔係偷錄。

## Considered Options

- **默認 keep-warm**(拒):mic 燈長著,直接違反用戶 constraint。
- **短窗口 warm(最後一次聽寫後 N 分鐘)**(拒):只覆蓋連續聽寫,
  唔覆蓋用戶投訴嘅「隔一段時間冇用」情境,等於冇解決。
- **App 自己改 Windows USB selective suspend**(拒):要 admin 權限、
  改 registry/裝置屬性,風險同可攜性都差;而且只解決單機。
- **文件叫用戶自己改 Windows 設定**(保留為輔助):可以寫落 README/設定
  頁提示,但唔可以係唯一解法,因為 app 要出街。
- **保留 pre-roll 一齊交付**(拒):會令轉錄出現用戶冇講嘅字。

## Consequences

- 待命模式係唯一可以同時滿足「≤0.5 秒 + 唯一 mic + mic 燈唔長著 +
  通用」嘅手段,但代價係用戶要記得開。
- Armed 時 mic 燈會亮 —— 呢個係用戶主動選擇嘅結果,唔再係 bug。
- `Recorder` 加 `prepare()` / `release()`,同 ring buffer;capture seam
  仍然係唯一 owner,唔新增第二個 warm stream 擁有者(見 ADR-0006 同
  `.scratch/architecture-deepening-2/issues/05`)。
- Dev 同打包版行為一致(無視 build 類型)。
- **條件性**:如果量度顯示 10 秒坐喺 ladder、enumeration 或 WASAPI
  engine 而唔係 device 喚醒,呢個 ADR 唔執行,狀態改為 Superseded,
  相應 ticket 取消。
