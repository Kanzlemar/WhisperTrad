# Spec — GPU 分析與模型建議 (GPU analysis & model recommendation)

Status: done — agreed in grilling and implemented 2026-12-28.

## Problem Statement

模型分頁列出九款目錄模型，每行只有描述、磁碟大小同安裝狀態。冇任何地方講呢部
機嘅 GPU 有幾多 VRAM，亦冇講每款模型要用幾多 VRAM。結果係揀模型靠估：部機夠
唔夠推 large-v2，要載入咗先知。

唯一現成嘅「VRAM」數字信唔過：`tools/bench_models.py` 用
`torch.cuda.max_memory_allocated()` 量，但 faster-whisper 行 CTranslate2、
唔經 torch，所以五款 Whisper 都係 8 MB，SenseVoice 就 ~950 MB。呢個數唔可以
攞嚟做需求。

## Solution

「模型」分頁新增一個 **「GPU 與建議」tile**；模型庫每行加 VRAM 需求同適合度。

- **GPU 分析**：顯卡名、總 VRAM、可用 VRAM、CUDA 狀態（可用／用唔到，用唔到
  要講原因）。入「模型」分頁時刷新一次，另有「重新檢查」掣。
- **VRAM 需求**：每款目錄模型顯示「最低 X GB · 建議 Y GB」，按而家設定實際
  會用嘅 compute type 計。最低 = 實測峰值；建議 = 最低 + 1 GB。
- **適合度**：總 VRAM ≥ 建議 → 夠；≥ 最低 → 勉強；< 最低 → 唔夠。可用 VRAM
  低過最低就另外提一句，唔改級別。
- **模型建議**：跟「語言→模型推介表」次序，揀第一個總 VRAM ≥ 最低嘅目錄
  模型（「勉強」照建議並標明）。`auto` 當廣東話，寫明「以廣東話推介表計」。
  一個都唔夠位就講「冇建議 model 夠位」。
- **「用呢個」**：只係喺 model dropdown 揀好嗰個 model（未儲存），要撳 footer
  「儲存變更」先生效。未安裝嘅建議係「安裝並使用」：行現有下載流程，裝完
  自動揀好個 model（仍然未儲存）。
- **唔會擋**：唔夠位嘅 model 照樣可以揀、可以裝；唔會自動轉 model 或轉 CPU。
- **自訂 repo**：標「未評估」，冇 VRAM 數、冇適合度標記。

### Agreed decisions (grilling, 2026-12-28)

| # | 題目 | 決定 |
|---|---|---|
| 1 | 功能範圍 | GPU 分析 + 逐款需求 + 建議；撳掣先轉，唔自動 |
| 2 | GPU 分析內容 | 顯卡名、總 VRAM、可用 VRAM、CUDA 狀態 |
| 3 | 每行欄位 | 最低／建議 VRAM + 夠／勉強／唔夠；磁碟大細照舊 |
| 4 | 數字來源 | 量度工具實測，UI 寫明係估算 |
| 5 | 唔夠 VRAM | 照標「唔夠」，唔擋、唔自動轉 |
| 6 | 自訂 repo | 標「未評估」，唔顯示 VRAM 數 |
| 7 | 排序 | 跟語言推介表；GPU 只篩走唔夠位 |
| 8 | 候選 | 成個模型目錄，未安裝都推介 |
| 9 | 最低／建議 | 最低 = 實測峰值；建議 = 最低 + 1 GB |
| 10 | compute type | 跟而家設定實際會用嘅（auto → 支援就 int8_float16） |
| 11 | 夠唔夠 | 總 VRAM 三級；free 低過最低另加提醒 |
| 12 | 位置 | 模型 tab 新增「GPU 與建議」tile |
| 13 | 用呢個 | 只揀好 model（未儲存），footer 儲存 |
| 14 | 刷新 | 入「模型」tab 一次 + 「重新檢查」掣 |
| 15 | 語言 auto | 當廣東話（yue）計，寫明係以廣東話推介表計 |
| 16 | 建議門檻 | 第一個總 VRAM ≥ 最低；勉強照建議並標明 |
| 17 | 未安裝建議 | 安裝並使用 → 裝完自動揀好 model（未儲存） |
| 18 | 冇 CUDA／CPU | 照顯示 GPU 資料；CUDA 用唔到就講明，唔出夠／唔夠標記 |

## Implementation Decisions

- **GPU probe — new module `gpu_info.py`.** The only code that touches the
  machine's GPU. `probe()` returns a snapshot: `name`, `total_mib`,
  `free_mib`, `cuda_usable`, `cuda_reason`, `compute_types`. It runs
  `nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv,noheader,nounits`
  with a timeout and parses GPU 0 (the CUDA device the app uses). CUDA
  usability comes from ctranslate2 (`get_cuda_device_count()` and
  `get_supported_compute_types("cuda")`), not from nvidia-smi being present.
  Every failure becomes an "unavailable" snapshot with a reason — never an
  exception to the GUI. Injectable runner so tests never touch the machine.
- **VRAM table — owned by `model_manager` (same owner as 模型目錄).**
  `VRAM_PEAKS_MIB[(model_id, compute_type)] = peak_mib` holds the measured
  peaks: float16 and int8_float16 for the Whisper models, float16 only for
  SenseVoice (its loader hardcodes float16). 最低 is the peak; 建議 = peak +
  1024 MiB (`VRAM_HEADROOM_MIB`) — derived in `vram_requirement`, not stored. A
  missing `(id, compute_type)` pair is 未評估 (no numbers, no badge), never a
  formula guess. A header comment records the GPU (RTX 3080 10 GB), driver,
  ctranslate2 version, date, and the tool that produced the numbers.
- **Fit + recommendation — new pure module `model_fit.py`** (no Qt, no GPU
  calls). `fit_level(total_mib, min_mib, rec_mib)` → good/tight/low;
  `recommend(language, total_mib, requested_compute_type, supported)` → a
  dict (model_id, level, language, min_mib, rec_mib, compute_type) or None.
  Language mapping: `auto` → yue; `zh-CN`/`zh-TW` → zh; `yue`/`en` as
  themselves. It reads the language shortlist and catalog from
  `model_manager` (no second copy of the order). Returns None when no
  shortlist model meets 最低.
- **Effective compute type.** Same resolution as the transcriber:
  `resolve_compute_type("cuda", cfg["model"].get("compute_type"))` using the
  probe's supported types; SenseVoice (funasr) is always float16 because its
  loader ignores compute_type. If the resolved type has no measured entry →
  未評估. When `device` is `cpu` the app shows 「而家用 CPU 聽寫」 and keeps
  showing the GPU snapshot + GPU fit badges (the badge describes the GPU; the
  compute type is resolved the CUDA way); when CUDA is unusable no badge is
  shown. Displayed numbers: GB to one decimal (MiB ÷ 1024).
- **Measurement tool — `tools/measure_vram.py`.** For each catalog model ×
  measured compute type: one fresh subprocess (no leaked allocations), load
  the catalog checkpoint through the real loader (the same faster-whisper /
  funasr path the app uses), run `bench/錄製 (4).wav` (14.4 s) with the app's
  default transcription settings (including the language="zh" retry for
  Cantonese fine-tunes), and sample `nvidia-smi --query-gpu=memory.used`
  every ~0.1 s in a thread during load and inference. Peak = highest sample −
  lowest sample before loading. Outputs a table + JSON that feeds
  `VRAM_PEAKS_MIB`; `--merge` adds a re-measured pair to an existing JSON.
  Measured on the RTX 3080 10 GB. Sources: the catalog repo for CT2 models,
  a fresh full-precision (quantization=None) CT2 conversion for
  `whisper-large-v2-cantonese` and the existing full-precision
  `.models/whisper-small-cantonese` for the small fine-tune — i.e. what
  模型庫 installs. Raw run: `.scratch/gpu-analysis/vram-measurements.json`.
- **GUI — `settings_gui.py`.**
  - `_ModelPage` gets a third tile, **「GPU 與建議」**, full-width under the
    two existing tiles: GPU name / total / free / CUDA state, the
    recommendation (name, 最低／建議, 夠／勉強／唔夠, the compute type used),
    the 「用呢個」／「安裝並使用」 button and 「重新檢查」.
  - The probe runs when the 模型 tab is shown and on 重新檢查, off the UI
    thread (same worker + signal pattern as `_MicTest` / `_ModelInstall`);
    the rows and tile refresh when the snapshot lands. A failure shows
    「分析唔到」 with the reason, not a traceback.
  - `_ModelManagerPage._make_row` gains the 最低／建議 line and the fit badge
    (also in the accessible names). Custom-repo rows show 「未評估」.
  - 「用呢個」 selects the matching preset id in `self.model`
    (`<catalog id>` when it is a built-in preset option, else
    `installed:<catalog id>` after install) — it never calls `save()`.
    `model_resolution.preset_for_catalog` owns the mapping
    (`whisper-large-v3-turbo` → `whisper-turbo`).
  - After an install the model combo is rebuilt
    (`_ModelPage._fill_model_options`) so the newly installed model is
    selectable; the 「安裝並使用」 path (`install_and_select`) then selects it.
  - The tile follows the unsaved widget choices (language, device) live, like
    the 目前模型 tile does; saving makes them the new cfg.
  - `free < 最低` adds a reminder line in the tile (not a badge change).
- **What does not change**: the catalog, the language shortlist, install /
  uninstall flows, `settings.json` schema, and the transcriber. No new
  settings keys.

### Measured VRAM peaks (MiB)

RTX 3080 10 GB · driver 621.40 · ctranslate2 4.8.1 · 2026-12-28 ·
`bench/錄製 (4).wav` (14.4 s) · baseline subtracted.

| Model | float16 | int8_float16 |
|---|---:|---:|
| sensevoice | 1294 | — (loader hardcodes float16) |
| whisper-tiny | 374 | 296 |
| whisper-base | 451 | 372 |
| whisper-small | 961 | 612 |
| whisper-medium | 2389 | 1356 |
| whisper-large-v3 | 4131 | 2450 |
| whisper-large-v3-turbo | 2331 | 1362 |
| whisper-small-cantonese | 894 | 622 |
| whisper-large-v2-cantonese | 4333 | 2419 |

## Testing Decisions

- `model_fit` — boundaries of the three levels (total == 最低 → 勉強;
  total == 建議 → 夠; below 最低 → 唔夠); recommendation order from the
  language shortlist; auto → yue; zh-CN/zh-TW → zh; no model meets 最低 → None;
  勉強 still recommended; unmeasured compute type → unassessed; 建議 == 最低 +
  1024.
- `gpu_info` — fake nvidia-smi output parses; missing binary / timeout / bad
  output → unavailable snapshot with a reason; ctranslate2 device count 0 →
  cuda unusable. No real GPU or nvidia-smi in tests.
- `settings_gui` — tile shows the snapshot; 「用呢個」 selects the dropdown
  item without saving (still dirty); footer save writes `model.preset`;
  「安裝並使用」 calls the existing install path and selects after done; row
  badges for 夠／勉強／唔夠／未評估. Same `_pump()` style as the existing GUI
  tests, no rendered window.
- `model_manager` — VRAM table lookup / requirement derivation; every catalog
  id has its measured compute-type entries (guard against a new catalog model
  shipping without numbers).
- `tools/measure_vram.py` is a dev tool; its numbers are committed in the
  table with provenance, not produced in CI.

## Out of Scope

- Benchmarks / speed scores, or picking a model by measured speed.
- Auto-switching models, auto CPU fallback, blocking selection or install.
- Live GPU monitoring / polling; multi-GPU choice (only CUDA device 0).
- CPU or system-RAM requirements; CPU fit badges.
- Estimating VRAM for custom repos.
- Measuring VRAM on the user's machine at runtime, or updating the table from
  the network.
- A compute-type picker in the GUI (unchanged).

## Further Notes

- Facts that shaped the design: this machine is an RTX 3080 10 GB (10 240 MiB;
  5 197 MiB free at grilling time); the app's `compute_type` default is `auto`
  (prefers int8_float16) while this machine's `settings.json` still says
  `float16`; `device` is just a setting — nothing probes the GPU today.
- `tools/bench_models.py`'s VRAM column is misleading (torch-only); the new
  measurement tool supersedes it for requirements. Fixing the old bench output
  is not part of this spec.
- Eight of the nine catalog models are already in local caches
  (`HF_HOME=D:\hf-cache`, `MODELSCOPE_CACHE=D:\ms-cache`); only
  `whisper-tiny` (75 MB) was missing and was downloaded for the measurement.
- `whisper-large-v2-cantonese` needed a fresh full-precision conversion
  (the `.models` copy on this dev machine is an old int8_float16 conversion);
  it was converted into `.tmp/measure/` only for the measurement, not
  installed into the app's models dir. `whisper-large-v3` was measured from
  the catalog's Systran repo, not the local int8 conversion.
- Glossary terms added to `docs/glossary.md`: GPU 分析, VRAM 需求, 實測峰值,
  VRAM 適合度, 模型建議, 未評估.
- No ADR: these are reversible UI/data decisions, and the reasoning is
  captured here.
