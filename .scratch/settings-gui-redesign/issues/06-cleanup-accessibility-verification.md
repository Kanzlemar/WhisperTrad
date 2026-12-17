# 06: 清尾 — 刪舊 form、無障礙、文件同真窗驗收

**What to build:** 收尾：刪走舊 `_Page` grid／`add_row`／舊 per-page 儲存掣
等死碼同 hard-coded hex QSS；所有 setting control 有 accessible name、
tab 順序由 top bar → tiles → footer；更新 glossary／spec（settings GUI 唔再
係 sidebar 六頁，而係控制中心四個 tab）；跑全 test suite；開真窗截
dark／light 圖，100%／200% DPI 確認冇隱形字、冇斷字、冇被 cut、視窗唔會
被撐高；最後逐張 ticket 對 acceptance 並標 done。

**Blocked by:** 03 — 錄音 tab；04 — 模型 tab；05 — 外觀 tab

**Status:** ready-for-agent

- [ ] 舊 `_Page` grid 手砌、raw `QLabel` setting label、每頁 `save_button`、
      hex `setStyleSheet` 全部刪走；settings window 唔再引用佢哋。
- [ ] 所有 setting control 有 accessible name；tab 順序 top bar → tiles →
      footer；focus 可見。
- [ ] `docs/glossary.md` 更新：settings GUI 係控制中心（四個 tab：
      聽寫／錄音／模型／外觀；pill tabs、tiles、window-level footer），
      唔再寫 sidebar 六頁；spec Status 更新。
- [ ] 全 test suite 綠（venv python 3.10、UTF-8 mode、offscreen）；真窗
      dark／light 截圖檢查通過；冇 console 錯誤。
- [ ] 01–06 每張 ticket 嘅 acceptance 逐條核對並標 done／resolved。
