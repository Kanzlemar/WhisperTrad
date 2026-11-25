# 02: 非同步開咪 — OPENING 狀態、學一次 ladder、假 hold 修正、hook watchdog

**What to build:** 撳完 Ctrl+Win 之後,個 app 唔會再喺 keyboard hook 上面
等咪高峰開。hook 即刻返,咪高峰喺背景開;開得慢有誠實嘅
「開啟咪高峰…」,開好即轉黃;慢開期間放手唔會再產生空轉錄。同時
ladder 學識部機嘅可用採樣率,之後每次只開一次 stream。

**Blocked by:** 01 (需要毫秒 timing 去證明 acceptance)

**Status:** ready-for-agent

- [ ] Hook callback 唔再做任何 I/O;keydown → `handle_event` 返回 <10 ms
- [ ] 咪高峰已醒時,keydown → `RECORDING` ≤300 ms(用 ticket 01 嘅
      timing 行證明)
- [ ] 300 ms 內 ready:行為同今日一樣,黃色 recording,短按零閃爍
- [ ] 300 ms 後仍未 ready:出「開啟咪高峰…」狀態,ready 後轉黃
- [ ] `OPENING` 期間放手 → 當短 tap discard + 誠實 error,零空轉錄
- [ ] 成功路徑每次 dictation 只開 1 次 InputStream;第一次行完整階梯,
      第二次直接用已知可用 rate
- [ ] Device 更換 / 消失 / host API 改變後會重學,唔會用過期 cache
- [ ] Hook watchdog:callback 停留 >2 秒會 log 並出 warning bubble
- [ ] 刻意推翻嘅 pinned test 已更新(native fallback 2 次 → 1 次,
      全 fallback 3 次 → 2 次),settings 咪高峰測試仍然綠
- [ ] 全套 test 綠
