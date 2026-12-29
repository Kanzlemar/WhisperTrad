# Packaging: portable WhisperTrad.exe

One command produces a `dist/WhisperTrad/` folder that runs on another
Windows 11 + NVIDIA GPU machine with **no Python installed**.

## What you get

```
dist/WhisperTrad/
├── WhisperTrad.exe      <- double-click to run
├── settings.json        <- writable, next to the exe (user-editable)
└── _internal/           <- PyInstaller bundle + dependencies (NO models)
    ├── nvidia/          <- cuBLAS / cuDNN / cuNvrtc DLLs (collect_all)
    └── <python runtime + pip deps>
```

**The bundle carries no model checkpoints.** The download is the user's job,
in-app: on first launch the warmup notice says 「未有模型 · 去設定 → 模型管理
下載」; the user opens Settings → 模型管理 and installs a model (sensevoice
~940 MB is the recommended first install, covering zh/yue/en/ja/ko; bigger
whisper fine-tunes are optional). Downloads land in the writable `models/`
folder next to the exe and are registered in `settings.json`
(`model.installed`), which the 模型 page dropdown lists.

## How to build

1. Use the **Python 3.10** environment that has `faster-whisper`,
   `ctranslate2 (cuda)`, `funasr`, `torch`, `transformers`, `tokenizers`,
   `PySide6`, `opencc`, `sounddevice`. (`transformers`/`tokenizers` are
   bundled for the in-app CT2 conversion behind 模型管理 installs.)
2. `pip install pyinstaller`
3. From the repo root:
   ```
   py -3.10 packaging/build.py
   ```
   No model inputs are needed — the build does not read `.models/` or any
   snapshot directory.
   Add `--zip <path>` to also write a distributable archive after
   verification, e.g.
   `py -3.10 packaging/build.py --distpath D:\build\WhisperTrad --zip D:\build\WhisperTrad.zip`.
4. The build self-verifies via `packaging/verify_bundle.py`, which asserts
   the runtime assets (silero VAD onnx, pystray/PIL modules) **and** that
   `_internal/model` contains no checkpoints (regression guard for the
   no-bundled-models contract).
5. Sanity-check the produced exe manually:
   - double-click -> notice 「未有模型 · 去設定 → 模型管理下載」
   - in Settings → 模型管理 install `sensevoice` (real network download),
     then dictate -> notice 「模型就緒 · SenseVoiceSmall」 and the 模型
     dropdown now lists `installed:sensevoice`.

The build is **not** CI-automated (no runner with a GPU/CUDA environment).

### Building outside a sandboxed repo

If the repo folder carries a Windows sandbox `Low Mandatory Level` ACL, a
build into `dist/` inherits that label; Windows UIPI then blocks the exe's
tray icon and Ctrl+Win hotkey (the build's `verify_bundle.py` check fails
with `LOW INTEGRITY`). Keep the repo ACL intact and build outside it:

```
py -3.10 packaging/build.py --distpath D:\build\WhisperTrad
```

- `--distpath`: output parent directory for `WhisperTrad/` (default:
  `dist/` inside the repo). Only `<distpath>/WhisperTrad` is replaced;
  sibling files in `<distpath>` are never deleted.
- `--workpath`: optional PyInstaller `--workpath` directory, forwarded when
  given (handy for keeping build intermediates off the repo drive/ACL).
- `--preserve-user-data`: if `<distpath>/WhisperTrad` already exists, move
  `models/`, `settings.json` and `app.log` into a sibling backup directory
  before the old bundle is removed, then restore them after the build —
  even when the build fails. A restored `settings.json` is not overwritten
  with the factory defaults.
- `--zip <path>`: after `verify_bundle.py` succeeds, write a ZIP64 archive
  (`ZIP_DEFLATED`, entries under `WhisperTrad/`) to `<path>`. It refuses
  to run if `models/` or `app.log` exists in the bundle, skips stray
  `tmp*.ico` files, and cannot be combined with `--preserve-user-data`
  (build a clean release folder).

## What the spec script does

- `collect_all()` for the `nvidia-*` pip packages (cuBLAS, cuDNN, cuNvrtc)
  and for `funasr`/`torch`/`torchaudio` hidden imports, so the frozen build
  finds the CUDA DLLs under `_internal/nvidia/...` — matching the
  frozen branch of `transcriber.nvidia_bin_dirs()`.
- Writes a fresh, normalised `settings.json` at the folder root with
  `model.preset="sensevoice"` (the first install the user is pointed at).
- Writes the build stamp (`build.json`) for the startup banner.
- Does **not** include the `.NET` shim (`WisprTrad.cs`) or any exe of it,
  and does **not** copy any model checkpoints.
