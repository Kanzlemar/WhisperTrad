# ADR-0006 — 錄音 ladder:學一次之後直開

- Status: Accepted
- Date: 2026-11-25

## Context

`open_capture` 係錄音裝置嘅唯一擁有者(dictation 同 settings 咪高峰測試
共用),現行做法係每次 start 都「先試 requested rate → 失敗 → 再 query
一次 device → 開 native rate → 喺 process 內 resample」。

用戶部機嘅 C270 webcam mic 只支援 48 kHz,所以**每一次** dictation 都
一定行失敗分支:3 次 device enumeration + 2 次 `Pa_OpenStream` +
1 次 `Pa_StartStream`,而且全部喺 keyboard hook thread 上同步做。
app.log 有 764 條 `16000Hz unsupported, opened at native 48000Hz`
證明呢條路徑係常態,唔係例外。

呢個成本對所有用「只支援 native rate」裝置嘅用戶都存在,而且同
`.scratch/architecture-deepening-2/issues/05` 嘅「single owner」決定
一致 —— 所以應該喺同一個 seam 修,唔應該喺外面加 cache。

## Decision

Ladder 由「每次重行」改為「學一次,之後直開」:

- Device resolve 一次過拎到 index 同 native `default_samplerate`
  (重用同一次 `query_devices()` 結果,唔再重複 enumeration)。
- 記住「呢個 device 用邊個採樣率開得成功」,之後每次直接用已知可用
  嘅 rate 開**一次** stream。
- 失敗階梯保留(requested → native → 系統預設),但只喺第一次、
  或者 device / host API 改變之後才重行。
- Cache 以 `(device, sample_rate)` 為 key,entry 只記 `{index, rate}`。
  Key 保留 device 名而唔係得 index —— index 會隨插拔同 device 次序變;
  device 名一變就係 cache miss。

## Considered Options

- **只加 cache、唔改 ladder**(拒):慳咗 enumeration,但仍然每次多一次
  必定失敗嘅 `Pa_OpenStream`。失敗嘅 open 唔係免費 —— 佢正係最可疑嘅
  device 喚醒點。
- **完全去掉 requested-rate 嘗試,永遠開 native + resample**(拒):
  對真正支援 16 kHz 嘅裝置會白做 resample,而且改變咗「config 嘅
  sample_rate 有意義」呢個語義。
- **每個 device 寫死一個 rate 落 settings**(拒):settings 會隨機器漂移,
  而且用戶換 device 之後要手動修。

## Consequences

- 冷啟動（或者換 device 之後）第一次仍然行完整階梯：native fallback 2 次
  open、全 fallback 3 次。**由第二次起**才變成 1 次 open + 0 次
  enumeration，所以既有 pinned test 嘅次數唔變，另加新 test 釘住「第二次
  只開一次」。
- Learned entry 只記 index + rate，唔會每次 re-enumerate 去驗證 device 係
  咪仲喺同一個 index。收穫係零 enumeration；代價係如果 device 拔插之後
  另一個 device 佔用同一個 index，會開錯 mic 直到 open 失敗（失敗就會清
  cache 重行階梯）。呢個係刻意 trade-off：dictation 每次要快，而 index
  衝突係罕見事件。
- Settings 咪高峰測試共用同一條 ladder，所以自動受惠 —— 但 cache 由
  `Recorder` 擁有，dictation 之外嘅 caller（包括 GUI 咪高峰測試）每次
  仍然行一次完整階梯；一次測試唔值得記住 device。
- Cache 要處理 device 消失/新增:resolve 失敗就清 cache 重行階梯。
- 第二個清 cache 嘅觸發點(實作落地後加入):`Recorder.start()` 失敗都會
  丟棄該個 learned entry,下次 press 重行完整階梯 —— 寧願重付一次階梯,
  都唔好攞住一個已知開唔到嘅 rate 打落去。
- `open_capture` 嘅回傳值仍然係 `(stream, rate)`,對外簽名不變。
