# SPEC: Portable WhisperTrad — 開盒即用 Windows EXE

Triage label: `ready-for-agent`

## Problem Statement

現時 WhisperTrad 只係一堆 `.py` 檔,要喺目標機自行裝 Python 3.10、
`faster-whisper`、`ctranslate2 (cuda)`、CUDA/cuBLAS/cuDNN、OpenCC、PySide6,
仲要人哋自己去 download 個 Whisper model。要用,部機要幫手 setup 成個環境,
唔得「掟過去就用」。而且 code 依賴一個實體 `python.exe` 去 spawn 子進程
(converter + settings GUI),根本唔識喺打包嗰陣存活。

## Solution

將成個 WhisperTrad 打包做一個 **PyInstaller `--onedir` folder**:
使用者「double-click `WhisperTrad.exe` 就用」,唔使裝 Python,
只要部機已有 NVIDIA GPU + CUDA driver。所有隊友(OpenCC converter、
PySide6 settings GUI)都 **inline 埋入同一個 exe / 同一個 process**,
唔再 spawn 任何 `python` 子進程。

- 交付形式:`WhisperTrad/` folder(一個 `WhisperTrad.exe` + `_internal/` + `settings.json`)
- Model:兩個轉錄 backend 都 built-in 跟埋 — `faster-whisper-small`(CTranslate2,461MB)同 SenseVoiceSmall(funasr),分別放 `_internal/model/whisper-small/` 同 `_internal/model/sensevoice/`,啟動直接 load,唔再網上 download
- Model 預設 backend 依家係 `funasr`(settings.json `model.backend` = `"funasr"`),所以 SenseVoice 模型係打包時嘅首要考慮;whisper 保留為 fallback
- 錄音裝置預設 `"default"`(真 portable,唔硬指某隻咪)

## User Stories

1. As a recipient with an NVIDIA GPU, I want to double-click `WhisperTrad.exe` and use it immediately, so that I don't have to install Python or any pip packages.
2. As a recipient, I want the app to work offline after first launch, so that my dictation doesn't depend on network availability.
3. As a recipient, I want the bundled Whisper model to load from the program folder, so that the program never redownloads a model from HuggingFace.
4. As an end user, I want to press the configured hotkey (Ctrl+Win) to start recording, so that I can dictate by voice.
5. As an end user, I want the recorded audio to be transcribed locally on my GPU, so that my audio never leaves the machine.
6. As a Cantonese/Chinese speaker, I want transcribed Simplified Chinese to be rendered as Hong Kong Traditional colloquial text, so that the output matches how I speak.
7. As an end user, I want the converted text to be pasted automatically into the focused window, so that dictation flows into the cursor position.
8. As an end user, I want the floating status bubble to show recording/processing/done/error states, so that I have feedback on the pipeline lifecycle.
9. As an end user, I want to open the Settings window and pick the recording device and hotkey without quitting the app, so that I can tune behaviour interactively.
10. As an end user, I want the Settings window to run in parallel with the main hotkey loop, so that dictation still works while settings are open.
11. As an end user, I want the built folder to run on any Windows 11 machine with an NVIDIA GPU, so that portability is real (default mic, no kext-specific names).
12. As a developer, I want the build to be one reproducible command, so that I can ship updates consistently.
13. As a developer, I want the converter to run in-process rather than as a subprocess, so that there is no dependency on a separate Python process.
14. As a developer, I want everything (converter + settings GUI) inside the single exe so that the portable artifact has a flat, self-contained footprint.
15. As an operator, I want the app to start after a configurable cold boot delay proportional to model/DLL extraction... (boolean)
16. As an end user, I want a recognizable tray icon with a Settings action, so that I can launch configuration from the tray too.

注: User story #15 has a couple of leftover fragments from the discussion (strings/boolean) — dropping it as not real requirement. Keep 15 stories.

## Implementation Decisions

- **Packager**: PyInstaller `--onedir`(單一 folder + 一個主 exe),deliberately *not* `--onefile`: the app ships CUDA cuBLAS/cuDNN DLLs (GBs) + a 461 MB model; a onefile would self-extract these to temp on every launch, adding delay and temp-disk usage, for no size benefit. Seam → `packaging/` script.
- **Broad target**: single exe, single process, no spawned Python: converter and settings GUI are inline into the main process.
- **Converter inline**: delete the 4-byte length-framed stdin/stdout subprocess protocol and the `converter.python_exe`/`script` settings. Wholesale the OpenCC call + `POST_FIX` table become a plain in-process function call.
- **Settings GUI inline**: PySide6 app launches on a **dedicated QApplication thread**, kept separate from the main Win32 `GetMessageW` keyboard-hook loop, so the hotkey loop stays responsive while the settings window is open (decision i from the interview). The settings GUI is no longer `Popen([sys.executable, settings_gui.py])`.
- **Frozen-aware resource paths**: replace hardcoded `MODULE_DIR` usages with a pure function that branches on `sys.frozen`/`sys._MEIPASS` so that model path, `_tmp.wav` scratch, `settings.json`, and `app.log` resolve correctly under PyInstaller `_internal`.
- **Bundled models**: both transcription backends ship inside `_internal/model` and are queried by the `model.backend` switch, never via a network download:
  - `whisper-small/`: the CTranslate2 `faster-whisper-small` snapshot (config.json, model.bin, tokenizer.json, vocabulary.txt); `faster-whisper` loads from there by size/device/compute instead of the HuggingFace cache.
  - `sensevoice/`: the `iic/SenseVoiceSmall` snapshot (model.pt, model.yaml/config.json, tokens.txt, am.mvn); `_get_sensevoice()` passes the local dir path to funasr `AutoModel` instead of `model="iic/SenseVoiceSmall"` (which would `trust_remote_code` + download on first run).
- **SenseVoice / funasr deps**: funasr pulls in torch + torchaudio, which inflate the onedir well past the whisper-only footprint (torch + CUDA DLLs, model ~230 MB). Acceptable under the existing "GBs of DLLs anyway" packager rationale, but the `packaging/` spec must collect torch/funasr hidden imports explicitly and verify the `backend = funasr` path manually on the produced exe.
- **Default device**: `settings` default `recording.device` = `"default"`, and the shipped `settings.json` is normalised to `"default"` so the folder works on machines without the developer's Logi webcam.
- **Settings schema**: remove the `converter` key (no longer consumed). Keep `recording`, `hotkey`, `language`, `convert_to_traditional`, `model` — including `model.backend` (`whisper` | `funasr`), which selects which bundled model loads.
- **Legacy removal**: drop the `WisprTrad.cs`/`PressCtrlWin.cs` .NET shim from the distributable (no longer needed for Wispr Flow interception).

## Testing Decisions

- A good test here exercises **pure, dependency-free logic and config resolution**, not the PyInstaller build or the GPU/audio pipeline. We never unit-test the actual Win32 hook, CUDA transcription, or the megabyte DLL packaging — those are verified manually by running the produced exe.
- Existing seam: `settings.py` is already unit-driven (test_settings.py runs with no runtime deps). Extend that suite for the new schema default (`device` → "default) and the removal of the `converter` key.
- Seam for converter: expose the inline `convert(text)` pure function (OpenCC `s2hk` + `POST_FIX`), and test the `POST_FIX` replacements are applied after OpenCC, across the known phrases.
- New seam (small, pure): a `resource_path()` (or equivalent) helper toggled by a `frozen` flag — test it returns the `_internal`-relative path when frozen, and the source-dir path when dev, with a fake layout. This seam is the one place the path logic is pinned: it can be unit-tested without invoking PyInstaller.
- Prior art: `test_settings.py` (unittest, tempfile-based, no runtime deps) is the model for the new settings/route tests.

## Out of Scope

- Ship to machines without NVIDIA GPU/CUDA (a CPU `/int8` fallback path is explicitly out; portability is **to** GPU machines only).
- `--onefile` single-file distribution.
- The `.NET` Wispr Flow shim (`WisprTrad.cs`) — removed from the product.
- Fixing every Whisper model language-recognition edge case or OpenCC dictionary gaps.
- A signed/Auto-updating installer or an official `gh` release pipeline (no remote/token set up).

## Further Notes

- 會捫到淨 GPU load:startup is dominated by loading a 461 MB model + the cuBLAS/cuDNN context; that is acceptable.
- The user interview confirmed architecture choice: inline (VIP: "少坑、快 delivery、改動細"), device default, model bundled, PySide6 settings kept at (~200MB cost).
- Publishing is to a local doc (no issue tracker/remote configured).