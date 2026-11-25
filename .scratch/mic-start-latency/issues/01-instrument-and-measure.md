# 01: 量度 — 毫秒 log、九段 timing、咪高峰診斷、log rotation

**What to build:** 由「按下 Ctrl+Win」到「真係開始收音」之間每一段都有
毫秒級記錄,再加一個用戶自己撳嘅咪高峰診斷,令 10 秒延遲可以被歸因,
而唔係靠猜。同時令 app.log 唔再無限增長、唔再混住幾個版本嘅紀錄。

**Blocked by:** None (can start immediately)

**Status:** done (code) — the attribution measurement is pending: it needs
idle ≥15 min on the user's machine with the C270, which no agent can produce

- [x] 每一行 log 都帶毫秒 timestamp(`HH:MM:SS.mmm`),新舊 log 都讀得落
- [x] keydown → audio ready 分段記錄:hook 收到、`handle_event` 進出、
      device resolve、`query_devices`、open@requested(成功／失敗分開標)、
      query native rate、open@native、`stream.start()`、bubble paint
      (含慢路徑嘅「開啟咪高峰…」paint,同 locked-mode dictation)
- [x] 每次 dictation 嘅分段可以喺 log 一眼讀出邊一段食最多時間
      (一行 `T press …` summary)
- [x] Tray 有「咪高峰診斷」動作,對已設定裝置逐個 host API
      (MME / DirectSound / WASAPI / WDM-KS)量 open 同 `stream.start()`
      時間,結果寫 log 並喺 bubble 顯示摘要;唔會喺正常 dictation 路徑上跑
- [x] `app.log` 超過門檻時 rotate 做 `app.log.1`(只保留一份上一版)
- [ ] idle ≥15 分鐘後至少 3 次發作,log 足以填出「>70% 落喺邊一段」
      嘅歸因表 —— **等真機量度**
- [x] 既有 log 相關 test 更新並全綠;全套 test 綠(449 tests)
