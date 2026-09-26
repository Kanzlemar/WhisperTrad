# SPEC: Portable WhisperTrad — 開盒即用 Windows EXE

Triage label: `ready-for-agent`

## Problem Statement

現時 WhisperTrad 只係一堆 `.py` 檔,要喺目標機自行裝 Python 3.10、
`faster-whisper`、`ctranslate2 (cuda)`、CUDA/cuBLAS/cuDNN、OpenCC、PySide6,
仲要人地自己去 download 個 Whisper model。要用,部機要幫手 setup 成個環境,
唔得「掟過去就用」。而且 code 依賴一個實體 `python.exe` 去 spawn 子進程
(converter + settings GUI),根本唔識喺打包嗰陣存活。

## Solution

將成個 WhisperTrad 打包做一個 **PyInstaller `--onedir` folder**:
使用者「double-click `WhisperTrad.exe` 就用」,唔使裝 Python,
只要部機已有 NVIDIA GPU + CUDA driver。所有 team member(OpenCC converter、
PySide6 settings GUI)都 **inline 埋入同一個 exe / 同一個 process**,
唔再 spawn 任何 `python` 子進程。

- 交付形式:`WhisperTrad/` folder(一個 `WhisperTrad.exe` + `_internal/` + `settings.json`)
- Model:**唔捆任何模型**(ADR-0005,取代下面三模型清單)— bundle 只含
  runtime;用戶喺 Settings → 模型管理 自行下載(first install 建議
  `sensevoice`,~940MB)。下載落入 exe 隔離嘅 `models/` 可寫目錄,
  registry (`model.installed`) 係 source of truth。
  <details><summary>歷史:原先捆三個模型</summary>
  <p>
  - `whisper-large-v2-cantonese`(~1.5GB,當年 default preset)
  - `whisper-small-cantonese`(~0.9GB,fallback)
  - `sensevoice`/SenseVoiceSmall(~0.25GB)
  - 放 `_internal/model/{...}/` — 已於 ADR-0005 移除
  </p></details>
- **唔捆嘅 preset**(generic `whisper-small`、`whisper-turbo`)唔會存在於 bundle:
  唔入 GUI、唔入 settings schema,打包後唔會 show
- Model 缺失 fallback:本地 checkpoint 唔見 → 自動轉用 bundled `whisper-small-cantonese`,
  改為唔會再試網下載(現時 `small` fallback 需要 HF download,離線會 brick)
- 錄音預設 `"default"`(真 portable,唔硬指某隻咪)

## User Stories

1. As a recipient with an NVIDIA GPU, I want to double-click `WhisperTrad.exe` and use it immediately, so that I don't have to install Python or any pip packages.
2. As a recipient, I want the app to work offline after first launch, so that my dictation doesn't depend on network availability.
3. As a recipient, I want the bundled Whisper model to load from the program folder, so that the program never redownloads a model from anywhere.
4. As an end user, I want to press the configured hotkey (Ctrl+Win) to start recording, so that I can dictate by voice.
5. As an end user, I want the recorded audio to be transcribed locally on my GPU, so that my audio never leaves the machine.
6. As a Cantonese/Chinese speaker, I want transcribed Simplified Chinese to be rendered as Hong Kong Traditional colloquial text, so that the output matches how I speak.
7. As an end user, I want the converted text to be pasted automatically into the focused window, so that dictation flows into the cursor position.
8. As an end user, I want the floating status bubble to show recording/processing/done/error states, so that I have feedback on the pipeline lifecycle.
9. As an end user, I want to open the Settings window and pick the recording device and hotkey without quitting the app, so that I can tune behaviour interactively.
10. As an end user, I want the Settings window to run in parallel with the main hotkey loop, so that dictating still works while settings are open.
11. As an end user, I want the built folder to run on any Windows 11 machine with an NVIDIA GPU, so that portability is real (default mic, no device-specific names).
12. As a developer, I want the build to be one reproducible command, so that I can ship updates consistently.
13. As a developer, I want the converter to run in-process rather than as a subprocess, so that there is no dependency on a separate Python process.
14. As a developer, I want everything (converter + settings GUI) inside the single exe so that the portable artifact has a flat, self-contained footprint.
15. (dropped — leftover fragments from earlier discussion, not a real requirement)
16. As an end user, I want a recognizable tray icon with a Settings action, so that I can launch configuration from the tray too.

## Implementation Decisions

- **Packager**: PyInstaller `--onedir`(單一 folder + 一個主 exe),deliberately *not* `--onefile`: the app ships CUDA cuBLAS/cuDNN DLLs (GBs) + multi-GB models; a onefile would self-extract these to temp on every launch, for no size benefit. Seam → `packaging/` script.
- **Broad target**: single exe, single process, no spawned Python: converter and settings GUI are inline into the main process.
- **Converter inline**: delete the 4-byte length-framed stdin/stdout subprocess protocol and the `converter.python_exe`/`script` settings. The `converter.convert(text)` function (OpenCC `s2hk` + `POST_FIX` table) becomes a plain in-process call.
- **Settings GUI inline**: PySide6 app launched on a **dedicated QApplication thread**, kept separate from the main Win32 `GetMessageW` keyboard-hook loop, so the hotkey loop stays responsive while the settings window is open. The settings GUI is no longer `Popen([sys.executable, settings_gui.py])`. (PySide6 kept even if the GUI is not heavily used — it stays in the bundle.)
- **Frozen-aware path seam (two roots)**: replace hardcoded `MODULE_DIR` usages with a `paths.resolve_paths()` that branches on `sys.frozen`/`sys._MEIPASS` and returns **writable user root**. The location rules:
  - `settings.json`, `app.log`, `_tmp.wav` scratch → the **folder root** (next to the exe, `os.path.dirname(os.path.abspath(sys.executable))`) so a user can find and edit settings without digging into `_internal`.
  - bundled models → `sys._MEIPASS`(`_internal/model/...`) — immutable install data.
  - In dev mode both root to the module's source directory today.
- **CUDA DLL collection**: the dev-time `_NVIDIA_BINS` resolution (`sys.base_prefix/Lib/site-packages/nvidia/...`, `transcriber.py`) does **not** exist under PyInstaller — the packaged app has no real Python env. The `packaging/` script must `collect_all` the `nvidia-*` packages (cuBLAS/cuDNN/cuda_nvrtc) into `_internal`, and `transcriber.py` gains a frozen-aware resolver that returns the collected DLL dir inside the bundle (replacing `_NVIDIA_BINS` when frozen).
- **Bundled models**: both transcription backends ship inside `_internal/model/` and are queried by the `model.preset` switch, never via a network download:
  - `whisper-large-v2-cantonese/` + `whisper-small-cantonese/`: the local CTranslate2 checkpoints currently under `.models/` (1.49 GB and 0.93 GB — copy, don't re-download); `faster-whisper` loads from there by path instead of the HuggingFace cache.
  - `sensevoice/`: an `iic/SenseVoiceSmall` snapshot (model.pt, yaml/config, tokens, am.mvn); `_get_sensevoice()` passes the local dir path to `funasr.AutoModel` instead of `model="iic/SenseVoiceSmall"` (no trust_remote_code, no first-run download).
  - PRESETS `whisper-small`(generic) and `whisper-turbo` are **excluded** from the bundle and from the packaged GUI/settings; the dev PRESET table keeps them for dev loop only. In a frozen build the default preset `whisper-large-v2-cantonese` is the shipped default.
- **Missing-model fallback**: replace the current `resolve_whisper_source` → `"small"` network fallback with: if the configured local checkpoint is absent, route to bundled `whisper-small-cantonese` (offline-safe). Confirm the funasr/whisper engine fallback in `transcriber.py` also lands on bundled checkpoints only.
- **SenseVoice / funasr deps**: funasr pulls in torch + torchaudio + CUDA DLLs, inflating the onedir well past whisper-only footprint (the torch + CUDA DLLs live in the "GBs of DLLs anyway" packager rationale). The `packaging/` spec must collect torchai/funasr hidden imports explicitly and verify `preset = sensevoice` on the produced exe.
- **Default device**: `settings` default `recording.device` = `"default"`, and the shipped `settings.json` is normalized so the folder.host. 
- **Settings schema**: remove the `converter` key (no longer consumed). Keep `recording`, `hotkey`, `language`, `convert_to_traditional`, `model` — with `model.preset` selecting which bundled model loads.
- **Legacy removal**: drop the `WisprTrad.cs`/`PressCtrlWin.cs` .NET shim from the distributable (no longer needed for Wispr Flow interception).

## Testing Decisions

- A good test here exercises **pure, dependency-free logic and config resolution**, not the PyInstaller build or the GPU/audio pipeline. We never unit-test the actual Win32 hook, CUDA transcription, or the DLL packaging — those are verified manually by running the produced exe.
- Existing seam: `settings.py` is already unit-driven (`test_settings.py` runs with no runtime deps). Extend: the removed `converter` key, the bundled-only preset list, the shipped `device = "default"` default.
- Seam for converter: expose the inline `convert(text)` pure function (OpenCC `s2hk` + `T_FIX`), test `T_FIX` applies after OpenCC across the known phrases.
- New seam (small, pure): a `resource_path()`/two-root `resolve_paths()` helper toggled by a `frozen` flag — test it returns **the exe-dir next `settings.json`/`app.log`/`_tmp.wav` when frozen** (alongside `_MEIPASS` models!), and the source-dir paths when dev, with a fake layout. (`test_paths.py` already covers the single-root day; update for the two-root split.)
- The CUDA-DLL resolver (`_NVIDIA_BINS` vs frozen `_internal` dir) is a small pure seam too — test it returns the frozen dir when frozen, dev `site-packages/nvidia` when dev.

## Out of Scope

- Ship to machines without NVIDIA GPU/CUDA (a CPU `/int8` fallback path is explicitly out; portability is to GPU machines only).
- `--onefile` single-file distribution.
- The `.NET` Wispr Flow shim (`WisprTrad.cs`) — removed from the product.
- Bundling generic `whisper-small` or `whisper-turbo` — not part of the shipped model set.
- Fixing every Whisper model language-recognition edge case or OpenCC dictionary gaps.
- A signed/Auto-updating installer or an official `gh` release pipeline (no remote/token set up).
- PySide6 GUI polish — the GUI ships in the bundle but the user's future fixes are a separate concern.

## Further Notes

- Startup is dominated by loading a ~1.49 GB model + the cuBLAS/cuDNN context; that is accepted (default preset = `whisper-large-v2-cantonese`).
- Grilling (grill-me, stateless) confirmed: three bundled models (large-v2-cantonese default + small-cantonese fallback + SenseVoice), converter inline, settings.json at folder root, onefile refused, GPU-only, GUI kept-inline.