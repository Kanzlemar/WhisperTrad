# 02: 聽寫 dashboard — B 嘅 palette、tile 同六塊值 tile

**What to build:** 建立 Variant B 嘅 dark-first palette（canvas、tile、
border、primary text、caption、accent、success；light 一套對應值）同 tile
元件（caption → 大字值做主角 → helper → accent inline action）。「聽寫」
tab 變成 2 欄 × 3 行六塊 tile：

- 聽寫熱鍵：keycap 樣式顯示 `Ctrl + Win`；撳「更改 →」入 capture，撳新組合
  完成並更新 tile（沿用現有 HotkeyCapture 行為）。
- 麥克風：所選裝置名、accent 音量 bars；撳「試咪 →」觸發試咪流程。
- 語言：五個友善顯示值（自動偵測／廣東話／中文（簡體）／中文（繁體）／
  English），儲存值照舊 `auto`/`yue`/`zh-CN`/`zh-TW`/`en`。
- 簡體 → 香港繁體：右邊 switch，開／關有字。
- 輸出方式：貼上 (Ctrl+V)／逐字打字，儲存值照舊 `paste`/`type`。
- 目前模型：模型名大字 ＋ `CUDA · float16 · 本機`；撳入去跳去「模型」tab。

所有值連住真 settings state：改動即時反映喺 tile 同 footer dirty，儲存後
round-trip。唔再用 SettingCard row、唔用隱形 raw label。

**Blocked by:** 01 — 控制中心外殼

**Status:** ready-for-agent

- [ ] 聽寫 tab 係 2 欄 tile grid，六塊 tile 齊全（聽寫熱鍵／麥克風／語言／
      簡體→香港繁體／輸出方式／目前模型），caption、value、helper、action
      四層視覺分明；tile radius／padding／border 跟 B prototype。
- [ ] 顏色全部由 palette token 出；dark（canvas `#0B1220`、tile `#141D2E`、
      accent `#22D2FF`）同 light 下所有 tile 文字都清楚可讀，冇隱形 label；
      accent 可跟 `ui.accent`。
- [ ] 改語言／繁體／輸出方式即時更新 tile 值同 footer dirty；儲存寫入正確
      internal 值並 round-trip；reopen 見到新值。
- [ ] 聽寫熱鍵 tile 顯示 keycaps；「更改 →」入 capture、完成後更新 tile；
      原有 `combo()`／`set_combo()` 行為保留。
- [ ] 麥克風 tile 顯示所選裝置名同音量 bars；「試咪 →」真係觸發試咪；
      目前模型 tile 撳入去切換去「模型」tab。
- [ ] 新 tests 釘住六塊 tile、值綁定、dirty、跳 tab；現有 settings GUI
      tests 保持綠。
