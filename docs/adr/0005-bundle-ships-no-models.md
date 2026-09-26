# ADR-0005 — 便攜 bundle 唔捆任何模型,全靠模型管理下載

- Status: Accepted
- Date: 2026-08-21

## Context

ADR-0004 落地咗「模型管理」頁之後,bundle 仲繼續捆住三個模型
(`whisper-large-v2-cantonese` ~1.49GB、`whisper-small-cantonese`、
`sensevoice` ~940MB),令 dist folder 去到 ~3GB+,而大多數用戶只會用其中一個。
下載頁已經證明可以完全取代「跟機模型」:目錄、進度、取消、刪除、
自訂 repo 全都在。同時 ADR-0004 嘅刪除規則「block 刪最後一個模型」同
「bundled models adopt 入 registry」都係為捆模型世界而設。

用戶要求(2026-08-21):build 嘅時候唔好包任何 model,由 user 自行下載,
而且要確保下載頁 work。

## Decision

- **Bundle 零模型**:`packaging/build.py` 唔再複製任何 checkpoint 入
  `_internal/model`;`packaging/verify_bundle.py` 加斷言 —
  `_internal/model` 必須唔存在或係空,否則 build fail(防回歸 guard)。
- **First-run default preset = `sensevoice`**:最細(~940MB)、覆蓋
  zh/yue/en/ja/ko、`convert=False`(免 CT2 轉換,下載完即刻用得)。
- **Registry 開局係空**;`adopt_builtins` 縮做「清理 legacy builtin 條目」
  (舊版捆模型年代寫入 registry 嘅 `builtin: True` 條目指向已消失嘅
  `_internal/model/<id>`,係 phantom rows,清走;user 條目永遠唔會掂)。
- **`BUNDLED_IDS` 變空 tuple**;frozen 嘅「模型」頁 dropdown =
  已安裝(下載咗)嘅模型。呢個同時修復一個潛在 bug:舊邏輯將所有
  catalog id 由 `installed_preset_options` 排除,frozen dropdown 又只出
  `BUNDLED_IDS` — 冇捆模型嘅世界 dropdown 會變空,用戶下載咗都揀唔到。
- **刪除規則放寬**:只 block 刪 active preset;最後一個模型刪得。
  零模型係合法狀態 — warmup 失敗時偵測 `has_local_model()`(新 seam,
  settings 模組),通知「未有模型 · 去設定 → 模型管理下載」而唔係
  誤導性嘅「模型預載失敗」。
- Whisper 嘅 `resolve_whisper_source` fallback 鏈不變(本地 dir 唔見 →
  bundled Cantonese 路徑;個路徑喺 frozen 無模型時唔存在 →
  `_transcribe_whisper` raise FileNotFoundError → 路由返 SenseVoice,
  SenseVoice 又 frozen 無模型 → session 出 error bubble)。開發機照舊有
  `.models/` 時行得通;frozen 無模型嘅正確 UX 由 warmup 提示引導下載。

## Consequences

- dist 縮到只剩 runtime(CUDA DLLs + torch + funasr + transformers),
  用戶首裝只落一個模型。
- 用戶第一次用必須上網裝一個模型 — 「開盒即用、完全離線」由 bundle 移到
  「下載一次之後完全離線」。
- `docs/SPEC-portable-exe.md` 嘅 bundled-models 章節同 ADR-0004 嘅
  adopt/最後一個模型規則由呢個 ADR 取代(標注於各文件)。
