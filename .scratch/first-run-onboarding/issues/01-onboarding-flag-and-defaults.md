# 01 — 新增 `general.onboarding_completed` 旗標與打包預設值

Status: open

## 目標

喺設定 schema 同免安裝預設 `settings.json` 加入獨立布林旗標 `general.onboarding_completed`（預設 `False`），唔做任何從 `model.installed` 推斷嘅隱性遷移。

## 範圍
- `settings.py`
  - `DEFAULTS["general"]` 加入 `"onboarding_completed": False`
  - `_validate_general(cfg)` 驗證 `onboarding_completed` 必為 `bool`，非法值退回 `False`
  - 新增 `onboarding_completed(cfg)` helper（比照 `start_at_login(cfg)`）
- `packaging/build.py`
  - `SETTINGS` 加入 `"general": {"start_at_login": False, "onboarding_completed": False}`
- `test_settings.py`、`test_build.py`
  - 正向：預設 `False`、`True`/`False` round-trip、`onboarding_completed(cfg)` 讀取正確
  - 邊界／負面：非 bool 值（如 `"true"`、`1`、`None`）退回 `False`；**有 `model.installed` 非空但缺少 `onboarding_completed` 時仍必回傳 `False`**（防暗推斷回歸）；`build.py` 產出嘅 `settings.json` 明確含有 `general.onboarding_completed == False`

## 完成標準
- 相關 unittest 全綠、`tools/check.py --fast` 全過
- 唔改動其他既有 `settings.py` 行為
