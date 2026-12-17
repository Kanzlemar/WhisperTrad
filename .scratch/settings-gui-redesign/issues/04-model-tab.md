# 04: 模型 tab — 目前模型、模型選擇同模型庫 tiles

**What to build:** 用 B tile 語言重做「模型」tab：

- 「目前模型」摘要 tile：模型名大字 ＋ `CUDA · float16 · 本機` 一行 subtitle。
- 「模型選擇」tile：模型 combo（列 preset）、運算裝置 combo（cuda／cpu 顯示
  友善，儲存原值）。
- 「模型庫」tile：qfluentwidgets `SearchLineEdit` 搜尋；一行一個模型 row
  （名、一句 description、size、狀態 chip、右邊安裝／取消／刪除掣），
  row 之間 1px separator，清單喺自己 scroll area 入面；自訂 repo 安裝放
  底部。沿用現有 `mm.search`／install／uninstall 流程、progress、cancel、
  error、刪除確認，只改視覺。

**Blocked by:** 02 — 聽寫 dashboard（palette 同 tile 元件）

**Status:** ready-for-agent

- [ ] 模型 tab 有目前模型、模型選擇、模型庫三部分；模型 combo 列 preset、
      運算裝置 combo 儲存 `cuda`／`cpu` 原值；儲存後 reopen 保留。
- [ ] 模型庫用 `SearchLineEdit`；打字即 filter（例 cantonese、turbo）；
      row 顯示名、description、size、狀態；已安裝／未安裝用 theme token
      分明，唔用 hex。
- [ ] 安裝／取消／刪除／自訂 repo 流程照舊 work（fake backend tests 綠）；
      進度條同狀態文字用 B palette；刪除確認照舊。
- [ ] 模型庫清單喺自己 scroll area，唔會被 cut、唔再係一堵字牆；清空搜尋
      後列表返齊。
- [ ] `ModelManagerPageSmokeTest` 同模型相關 settings GUI tests 全綠。
