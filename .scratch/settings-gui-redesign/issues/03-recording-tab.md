# 03: 錄音 tab — 裝置同試咪 tile

**What to build:** 用同一套 B palette／tile 語言重做「錄音」tab：一塊
「錄音裝置」tile（combo 揀裝置，`default` 顯示「預設麥克風」，儲存值照舊
寫返 `recording.device` 原值）；一塊「試咪」tile（試咪掣、accent 色 live
meter、狀態字：閒置／錄緊／播緊／完成）。試咪行為不變：錄 3 秒、live RMS
meter、播返、錯誤出 InfoBar。狀態色用 palette token，唔再 hard-code hex。

**Blocked by:** 02 — 聽寫 dashboard（palette 同 tile 元件）

**Status:** ready-for-agent

- [ ] 錄音 tab 有「錄音裝置」同「試咪」tile；裝置 combo 列出可用輸入裝置，
      `default` 顯示「預設麥克風」，揀完儲存寫返原本 device 字串。
- [ ] 撳「試咪」照舊錄 3 秒、meter 跟 RMS 動、播返、狀態由 idle →
      recording → playing → done；失敗照舊出 InfoBar 並返 idle。
- [ ] 狀態字同 meter 顏色用 palette token，dark 同 light 都睇得清；唔再有
      hex `setStyleSheet`。
- [ ] 錄音 tab 切換、儲存、reopen 後裝置值保留；`_MicTest` tests 同錄音相關
      tests 全綠。
