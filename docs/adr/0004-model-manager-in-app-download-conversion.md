# ADR-0004 — 模型管理:App 內下載 + In-app CT2 轉換

- Status: Accepted
- Date: 2026-08-11

## Context

Settings GUI 要讓 user 自行管理模型:搜尋(策展目錄 + 語言→模型推薦表)、
下載(顯示 byte 級進度)、刪除、以及貼 HF repo id 自訂安裝。舊有
`SPEC-portable-exe.md` 寫明「bundled app 永遠唔會下載模型」;今次決定反轉
呢個 stance:跟機保留 bundled default + fallback(離線照用),但容許 user
選擇性聯網加裝/重載模型。跟機兩個廣東話模型
(`whisper-large-v2-cantonese`、`whisper-small-cantonese`)喺 HF 係
HF-format(transformers),唔可以直接用 faster-whisper load,要轉 CT2。

## Decision

- Settings GUI 新增「模型管理」sidebar page:搜尋 + 語言→模型推薦表、
  row-level 下載進度(byte/百分比/速度/取消)、刪除、貼 HF repo id
  自訂安裝。
- 下載落入**單一可寫模型目錄**(dev: `.models/`,frozen: exe 隔離
  `models/`),`settings.json` 嘅 `model.installed` registry 係 source of
  truth;first run 將 bundled 模型 adopt 入 registry(指返
  `_internal/model/<id>`,唔複製)。「模型」頁 dropdown = 內置 preset +
  已安裝項目。
- **In-app CT2 轉換**:bundle 埋 `transformers`,Whisper 架構 HF-format
  checkpoint 下載後用 `ctranslate2.TransformersConverter` 轉做本地 CT2。
  呢個係令「重載 = 一模一樣」成立嘅唯一方法(大廣東話模型冇現成 CT2
  twin)。
- 刪除規則:bundled 都可以刪(bundle 只係「預先種好」嘅狀態),但 block
  刪 active preset,同埋 block 刪最後一個模型。
- 全個下載/轉換行 QThread worker + Qt signals(沿用 `_MicTest` pattern);
  下載前檢查磁碟空間(轉換要 ~2x);轉換後刪走 HF 暫存回收空間。

## Considered Options

- **Pre-converted CT2 twins**(拒):細廣東話有
  `ylpeter/alvanlii-faster-whisper-small-cantonese`(483MB),但大嘅
  `whisper-large-v2-cantonese` 冇一模一樣嘅 CT2 twin,重載會變成「替代
  模型」。揀咗 transformers 轉換嚟保住「一模一樣」。
- **保護 bundled 唔刪得**(拒):user 明確要「內置模型都可以 delete,又可以
  download 返」。
- **淨係 curated 目錄**(拒):user 要「貼 repo 即裝」,開放 Whisper 系
  任意 repo。
- **`_internal` 當 immutable baseline,刪 bundled 只係 registry 標記**
  (拒):刪咗唔慳位、兩處邏輯分叉;統一用 writable dir + registry 先
  一致。

## Consequences

- Bundle 加入 `transformers` + `tokenizers`(torch 已為咗 funasr 喺度,
  增量有限);PyInstaller spec 要收集佢哋嘅 hidden imports。
- `SPEC-portable-exe.md` 嘅「永不聯網下載」改寫為「跟機離線可用 +
  可選聯網加裝」。
- `transcriber.py` 嘅 fallback 鏈更新:active 模型唔見 → 轉 bundled
  SenseVoice(覆蓋 zh/en/yue/ja/ko,細過 Whisper)。
- 凍結 build 嘅 `_internal` 實際可寫(portable folder);只有放咗入
  Program Files 先會刪唔到(出錯誤提示)。
