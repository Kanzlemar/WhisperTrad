# SPEC: 模型管理 (Model Manager)

Triage label: `ready-for-agent`

## Problem Statement

用戶想喺 settings GUI 入面自行管理模型:下載、刪除、同埋搜尋。假設佢想
講日文、韓文,佢希望可以喺 app 入面搜尋到合適嘅模型、睇到推介、直接下載
(要睇到進度),同埋唔要嘅模型可以刪走釋放磁碟空間。今日下載模型嘅唯一
方法係命令行(`tools/convert_whisper_models.py`,仲要係 HF-format 慢慢人手
轉 CT2),普通用戶根本冇得搞。跟機兩個廣東話模型亦冇得喺 GUI 度睇住
進度裝/移除。

## Solution

Settings GUI 加一個「模型管理」頁:內置策展模型目錄 + 搜尋 + 語言→模型
推介表;每個模型一行,有下載進度條(byte/百分比/速度/取消)同刪除掣;仲
可以貼任何 Hugging Face repo id 自訂安裝 Whisper 架構模型。所有下載同
in-app CT2 轉換都喺 GUI 入面跑,跟機嘅 bundled 模型都刪得、都下載得返。

## User Stories

1. As an end user, I want to open the Settings window and see a 模型管理 page, so that I can browse and manage models without touching the command line.
2. As an end user, I want to type a language name (日文 / 日本語 / Japanese / ja) into a search box, so that the catalog filters to models that support that language.
3. As an end user, I want to see a curated 語言→模型推介 shortlist when I search a language, so that I am pointed at the best-size/quality/trade-off model without doing research myself.
4. As an end user, I want each recommended model to show a short description (size, speed, accuracy notes), so that I can tell SenseVoice (fast, 5 languages) from Whisper large-v3 (accurate, 99 languages) at a glance.
5. As a Japanese speaker, I want to install a Japanese-capable model from the catalog, so that I can dictate in Japanese.
6. As a Korean speaker, I want to install a Korean-capable model from the catalog, so that I can dictate in Korean.
7. As an end user, I want to see which models are already installed and which are merely available, so that I don't download the same model twice.
8. As an end user, I want to see the on-disk size of each model before downloading, so that I can decide whether it's worth the disk space.
9. As an end user, I want to press a Download button on a model and watch a live progress bar (bytes, percentage, speed), so that I know the download is working and how long it will take.
10. As an end user, I want to cancel a download part-way through, so that I can stop a huge (multi-GB) model install I no longer want.
11. As an end user, I want a download that failed mid-way to resume from where it stopped on retry, so that I don't re-download gigabytes.
12. As an end user, I want a clear error message when a download fails (no network, repo gone, disk full), so that I know what went wrong and that the model simply stays "not installed".
13. As an end user, I want the app to check free disk space before starting a download, so that I don't fill my disk.
14. As an end user, I want the GUI to stay responsive while a model downloads or converts, so that I can keep using the settings window.
15. As an end user, I want to see conversion status when a Whisper fine-tune is being converted to CTranslate2, so that the "hang" after download is explained.
16. As an end user, I want to delete an installed model to free disk space, so that I can manage my storage.
17. As an end user, I want to delete a bundled (factory-shipped) model too, so that I can free up space even on the pre-seeded models I don't use.
18. As an end user, I want to re-download a bundled model that I deleted earlier, so that the model I get back is the exact same one that shipped with the app.
19. As an end user, I want to be told when I try to delete the currently active model, so that I don't accidentally break my working setup (I must switch first).
20. As an end user, I want to be prevented from deleting the very last remaining model, so that the app never ends up with no speech engine at all.
21. As an end user, I want a confirmation dialog before any multi-GB delete, so that I don't lose a model by misclick.
22. As a power user, I want to paste any Hugging Face repo id (e.g. a Whisper fine-tune) into the 模型管理 page and install it, so that I can use models that aren't in the curated catalog.
23. As a power user, I want the app to tell me when a repo is not Whisper-architecture, so that I know it can't be installed before wasting a download.
24. As a power user, I want the custom-installed model to be converted in-app and appear as a normal installed model, so that it behaves exactly like a catalog install.
25. As an end user, I want installed models to appear in the existing 模型 page dropdown alongside the built-in presets, so that I can switch to them as my active dictation model.
26. As an end user, I want the settings GUI to keep working offline, so that bundled defaults and the built-in presets are never blocked by a missing network.
27. As a recipient of the portable build, I want to install extra models into the writable folder next to the exe (not inside the program bundle), so that the install works without admin rights.
28. As a user who deleted a model another way, I want the app to fall back to SenseVoice when the active model is missing at dictation time, so that dictation never dies silently.
29. As a developer, I want the whole install/uninstall/recommend lifecycle testable through one interface with a fake backend, so that no test needs network or a GPU.
30. As a developer, I want the frozen build to bundle `transformers` so that in-app CT2 conversion works on end-user machines, so that re-downloading a bundled model returns the identical checkpoint.

## Implementation Decisions

- **One primary seam — 模型管理 module (`model_manager`)**: a deep, pure module
  that owns catalog lookup, 語言→模型推介, the install lifecycle
  (plan → download → convert → register), and uninstall (guarded by 模型刪除規則).
  Registry *reads* are single-owned by the settings module
  (`installed_models` / `installed_entry` / `installed_for_source` /
  `is_installed`); this module owns only registry *mutations*. Small interface:

  - `catalog()` → entries
  - `search(query)` / `recommend(language)` → filtered list / curated shortlist
  - `install(spec | repo_id, progress_cb, cancel_flag)` → installed model
  - `uninstall(model_id)` → error when active or last-remaining
  - `resolve_dir(model_id)` / `can_uninstall(model_id)` → entry dir + delete guard
  - `adopt_builtins(cfg)` → config with bundled models registered on first run

  No Qt, no huggingface_hub, no GPU imports at module import time — mirrors the
  dependency discipline of the settings module.

- **Internal injectable seam — hub backend**: the only piece that touches the
  network and conversion. Injected exactly like `whisper_loader` /
  `sensevoice_loader` in the transcriber (existing pattern): tests supply a fake
  that copies local fixture directories and reports synthetic progress. The
  default backend is the real one:

  - Download: `model_info(files_metadata=True)` for per-file sizes, then
    per-file `hf_hub_download(..., tqdm_class=<custom tqdm → progress callback>)`
    — this is the only reliable way to get byte-level progress in the GUI
    (`snapshot_download`'s `tqdm_class` only covers the aggregate file count).
    Whole-repo snapshots reuse the same file walk. Downloads are resumable via
    the huggingface_hub cache on retry.
  - Conversion: `ctranslate2.TransformersConverter` for Whisper-architecture
    HF checkpoints; requires `transformers` in the running environment (bundled
    in the frozen build; `torch` is already present for funasr).
  - Architecture guard: only Whisper-family (`openai-whisper` layout) repos are
    accepted; anything else errors before download starts.

- **Writable storage — 可寫模型目錄**: downloads land in a single writable
  models directory — dev `.models/`, frozen build `models/` next to the exe.
  The registry is the source of truth for what is installed and where.
  Since ADR-0005 nothing is pre-installed: the bundle ships no checkpoints,
  so every model the app runs was downloaded through this page.

- **Registry schema** (settled in grilling; `settings.json`, new key under
  `model`):

  ```
  "model": {
    "installed": [
      {
        "id": "catalog-id or repo-derived slug",
        "engine": "whisper | funasr",
        "repo": "owner/repo",
        "source_dir": "<absolute path>",
        "languages": ["yue", "zh", "en"],
        "size_bytes": 483547016,
        "builtin": false
      }
    ]
  }
  ```

  `builtin: true` marks adopted bundled models (still deletable, per the
  deletion rules). Downloads for builtins are re-adopted from their bundled
  path; re-downloads land in the writable directory.

- **Preset integration**: installing a model generates a preset id; the 模型
  page dropdown = built-in presets + installed models. The existing preset
  resolver learns to resolve generated preset ids to `source_dir`. No shared
  in-memory channel — the GUI and the main app still cold-read `settings.json`
  (existing convention).

- **刪除規則**: bundled models are deletable (the bundle is just pre-seeded
  state). Two guards: the active preset's model cannot be deleted (switch
  first), and the last remaining model cannot be deleted. Deletes physically
  remove files from wherever the model lives (writable dir or the bundle root)
  and update the registry.

  **Update (ADR-0005)**: the bundle now ships zero models, so the
  "last remaining model" guard is removed — zero installed models is a legal
  state (warmup points the user back at 模型管理). Only the active-preset
  guard remains. `adopt_builtins` is now a legacy-cleanup pass that drops
  phantom `builtin: True` rows written by older bundled-model builds.

- **模型目錄**: bundled, curated catalog shipped with the app (static in v1, no
  runtime fetch). Each entry carries id, engine, HF repo, languages, size,
  description, and a 語言→模型推介 shortlist (confirmed v1 table):

  | Language | Recommended (by rank) |
  |---|---|
  | ja | Whisper large-v3-turbo, SenseVoice, Whisper large-v3 |
  | ko | Whisper large-v3, Whisper large-v3-turbo, SenseVoice |
  | en | Whisper large-v3-turbo, Whisper large-v3, SenseVoice |
  | yue | bundled whisper-large-v2-cantonese, SenseVoice, Whisper large-v3 |
  | zh | SenseVoice, Whisper large-v3 |
  | light/small | Whisper small/base/tiny, SenseVoice |

  Bundled-fine-tune re-download sources: `alvanlii/whisper-small-cantonese` and
  `simonl0909/whisper-large-v2-cantonese`, both converted in-app (identical
  checkpoints, per ADR-0004).

- **GUI**: new 模型管理 sidebar page (search box, language quick-tags, model
  rows with status/size/progress/buttons, custom-repo input). Download and
  conversion run on a worker thread with Qt signals (the `_MicTest`/
  `_MicSignals` threading pattern). Progress rows update from the worker's
  queued signals; cancel sets a flag the worker polls.

- **SenseVoice source fix**: the dev loader switches to a local snapshot
  installed from `FunAudioLLM/SenseVoiceSmall` (the current `iic/SenseVoiceSmall`
  id is ModelScope-only and 401s on the Hub); the local-snapshot loading path
  already exists.

- **Fallback chain**: when the configured model is missing at dictation time
  (deleted out-of-band, bad disk state), route to bundled SenseVoice — it covers
  zh/en/yue/ja/ko and is far smaller than Whisper. Bundled-only default and the
  offline-first posture of the portable build are preserved; networking is only
  needed for optional installs.

- **Networking policy**: public repos only, no token. `huggingface_hub`
  auto-resumes partial downloads. Download-time disk check assumes ~2× the model
  size for converted fine-tunes (HF cache + CT2 output); the HF cache is cleaned
  after a successful conversion.

## Testing Decisions

- **What makes a good test**: exercise the 模型管理 module through its public
  interface with a fake hub backend (copies fixture dirs, emits synthetic
  progress, can be told to fail) and temp-dir models storage. No network, no GPU,
  no Qt event loop, no `transformers`/`faster-whisper`/`funasr` imports — the
  same discipline as the transcriber tests.
- **Modules tested**:
  - `model_manager` — search/recommend filtering; install happy path and
    failure/resume; uninstall guards (active model, last model, builtin flag);
    registry round-trip; custom repo install incl. the architecture guard.
  - settings additions — registry schema validation/migration, generated preset
    resolution, dropdown option list (built-in + installed) in dev and frozen.
  - transcriber fallback — missing active model routes to SenseVoice.
  - GUI wiring — the worker thread + signals choreography, driven with the
    `_pump()` pattern and fake streams/backends (no rendered window).
- **Prior art**: `test_transcriber.py` (injectable engine adapters), `test_settings.py`
  (dependency-free config), `test_settings_gui.py` (`_MicTest` with injected
  fakes + cross-thread signal delivery regression test).

## Out of Scope

- Non-Whisper architectures (wav2vec2, Paraformer, USM, ...) — rejected with an
  error, not installed.
- Live Hugging Face search beyond the curated catalog (a future stretch; the
  HF search API is public and unauthenticated, but v1 stays curated).
- Auto-updating catalog content (v1 catalog ships with the app).
- HF tokens / gated or private repos.
- Model accuracy/benchmark evaluation of recommended models.
- Deleting a model in a genuinely read-only install location (e.g. app under
  Program Files) beyond surfacing a clear error.
- Removing the existing dev `tools/` conversion script.
- Signed installer or an official release pipeline (unchanged).

## Further Notes

- Decisions captured in ADR-0004 (模型管理 + in-app CT2 conversion); this spec
  supersedes the "bundled app never downloads" line of SPEC-portable-exe.md with
  "ships offline-capable defaults + optional online installs".
- Glossary terms used throughout: 模型管理, 模型目錄, 已安裝模型, 語言→模型推介表,
  Preset, 可寫模型目錄, 自訂 repo 安裝, In-app CT2 conversion, 模型刪除規則
  (see `docs/glossary.md`).
- The frozen build's bundle root is writable in practice (portable folder); only
  Program Files placement makes deletes fail.
- `transformers` + `tokenizers` enter the bundle for conversion; PyInstaller
  spec must collect their hidden imports.
