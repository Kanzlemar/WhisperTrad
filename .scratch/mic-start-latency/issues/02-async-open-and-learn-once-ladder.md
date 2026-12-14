# 02: 非同步開咪 — OPENING 狀態、學一次 ladder、假 hold 修正、hook watchdog

**What to build:** 撳完 Ctrl+Win 之後,個 app 唔會再喺 keyboard hook 上面
等咪高峰開。hook 即刻返,咪高峰喺背景開;開得慢有誠實嘅
「開啟咪高峰…」,開好即轉黃;慢開期間放手唔會再產生空轉錄。同時
ladder 學識部機嘅可用採樣率,之後每次只開一次 stream。

**Blocked by:** 01 (需要毫秒 timing 去證明 acceptance)

**Status:** done (one acceptance needs a real-machine measurement: the
keydown → RECORDING ≤300 ms proof)

- [x] Hook callback 唔再做任何 capture I/O;keydown → `handle_event` 返回 <10 ms
      (設定讀取係 in-memory snapshot,唔係 disk I/O;維持原狀)
- [ ] 咪高峰已醒時,keydown → **`open_done` mark** ≤300 ms(用 ticket 01
      嘅 timing 行證明 —— 要喺真機量)。黃色 bubble 本身被 300 ms gate
      延後,所以驗收睇 `open_done`,唔係睇 bubble 幾時出
- [x] 300 ms 內 ready:行為同今日一樣,黃色 recording,短按零閃爍
- [x] 300 ms 後仍未 ready:出「開啟咪高峰…」狀態,ready 後轉黃
- [x] `OPENING` 期間放手 → 當短 tap discard + 誠實 error,零空轉錄
- [x] 成功路徑:冷啟動第一次行完整階梯(2 次 open),之後每次 dictation
      只開 1 次 stream,而且唔再 re-enumerate device;既有 pinned test
      (2 次／3 次)維持不變,另有新 test 釘住「第二次只開一次」
      (spec 已於 2026-12-15 同步修正,見 spec.md Testing Decisions)
- [x] Device 消失 + 開唔到 → 清 cache 重行階梯,並用新 rate 重學
      (同一 index 換咗第二支 device 嘅情況係刻意 trade-off,見 ADR-0006)
- [x] Hook watchdog:callback 停留 >2 秒會 log 並出 warning bubble
- [x] Settings 咪高峰測試仍然綠;全套 test 綠(449 tests)
- [x] 診斷同 dictation 共用同一個 InputStream factory(冇第二個 capture owner)
