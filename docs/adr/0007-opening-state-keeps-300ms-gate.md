# ADR-0007 — 錄音開始有 OPENING 狀態:300 ms gate 保留

- Status: Accepted
- Date: 2026-11-25

## Context

`.scratch/hotkey-gestures/issues/02` 定咗一條規則:黃色錄音 bubble 要等
press 過咗 300 ms tap 門檻才出,咁一個誤觸嘅短按就唔會閃一個 mic。
`GestureTimingTest` 釘住呢個行為。

但呢條規則同另一個事實衝突:黃色 icon 係 gate 喺 `session.recording`,
而嗰個 flag 要等**完全同步、喺 keyboard hook thread 上嘅**
`Recorder.start()` 返嚟才設。即係說:

- 開 mic 慢 10 秒 → 黃色 icon 慢 10 秒,中間完全冇 feedback;
- 用戶以為冇反應,再撳一次 → 變 double-tap locked mode;
- 更差:手勢計時嘅起點(`_down_t`)係喺 open **之前**取,所以 open 期間
  排隊嘅 KEYUP 一返嚟,`elapsed` 已經 ≥0.3 s,會被當成「hold」→ 即刻
  `stop_and_deliver` → 交付一個空轉錄。

即係「stray press 唔閃 mic」同「慢 open 要誠實」表面對立,但其實
可以並存:兩者講緊唔同嘅狀態。

## Decision

引入第三個狀態,唔改 300 ms 門檻本身:

- Session 生命週期變成 `IDLE | OPENING | RECORDING`(另加 `busy`)。
- `start_async(on_ready)` 係 hook 路徑:一入 `OPENING` 即返,stream 喺
  worker 開,成功才轉 `RECORDING` 並回呼。`start()` 本身保持公開、同步
  (直接呼叫者與 test 假件仍然用佢)。
- 300 ms 內 ready → 行為同今日一樣,出黃色 recording,短按零閃爍。
- 300 ms 後仍未 ready → 出「開啟咪高峰…」狀態(唔同色),ready 才轉黃。
  **渲染方式**:用現有 text pill(帶文字),唔新增第四個 raster mode ——
  加 mode 要改 bubble 嘅逐像素 rasteriser,而一個帶字嘅 pill 已經同時做
  到「唔同外觀」同「講清楚發生咩事」。原本寫嘅「唔同色圈」係過度指定。
- `OPENING` 期間 release → 當短 tap:discard + 誠實 error bubble,
  **唔會**產生假 hold,亦唔會交付空 audio。
- 手勢計時唔再包含 open 時間:有效按壓時長以 keydown→keyup 計,
  open 時間唔計入 tap/hold 判斷。

## Considered Options

- **Press-down 即刻出「開啟中」**(拒):最簡單最誠實,但會令誤觸短按
  閃一個 mic,直接推翻 `hotkey-gestures/issues/02` 嘅 UX 決定。
- **保持現狀,乜都唔出**(拒):慢 open 時用戶完全冇 feedback,而且
  「假 hold → 空轉錄」係真 bug,唔可以留。
- **改成 pure toggle 互動**(拒):徹底避開手勢時序問題,但改變咗用戶
  已經習慣嘅互動模型,而且同今次 bug 無關。

## Consequences

- `GestureTimingTest` 要加 OPENING 語義嘅 test;原本「hold timer 出
  recording bubble」嘅 test 仍然要綠。
- Bubble 唔新增 mode:「開啟咪高峰…」用現有 text pill 呈現(帶文字),
  動畫循環唔變。
- `Session.start()` 保持公開、同步;新增 `start_async(on_ready)` 做 hook
  路徑,controller 由 `start()` 轉用它。`busy` 語義不變。
- `OPENING` 期間取消只 invalidate 個 open token;實際關 stream 由
  in-flight worker 落腳時做(`Session.stop_if_opening`),所以 mic 指示燈
  會亮到嗰次 open 結束為止 —— 期間 `recording` 全程維持 False。
- 錄音期間 hook callback 變成 µs 級,順帶消除「Windows 靜靜拔掉過慢
  low-level hook」嘅風險。另加 callback 停留 >2 秒嘅 watchdog。
