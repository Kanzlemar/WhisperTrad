# Packaging: portable WhisperTrad.exe

One command produces a `dist/WhisperTrad/` folder that runs on another
Windows 11 + NVIDIA GPU machine with **no Python installed**.

## What you get

```
dist/WhisperTrad/
├── WhisperTrad.exe      <- double-click to run
├── settings.json        <- writable, next to the exe (user-editable)
└── _internal/           <- PyInstaller bundle + dependencies + models
    ├── nvidia/          <- cuBLAS / cuDNN / cuNvrtc DLLs (collect_all)
    ├── model/
    │   ├── whisper-large-v2-cantonese/   (default preset)
    │   ├── whisper-small-cantonese/      (fallback preset)
    │   └── sensevoice/                   (SenseVoiceSmall snapshot)
    └── <python runtime + pip deps>
```

## How to build

1. Use the **Python 3.10** environment that has `faster-whisper`,
   `ctranslate2 (cuda)`, `funasr`, `torch`, `transformers`, `tokenizers`,
   `PySide6`, `opencc`, `sounddevice`. (`transformers`/`tokenizers` are
   bundled for the in-app CT2 conversion behind 模型管理 re-downloads.)
2. `pip install pyinstaller`
3. Prepare a local SenseVoice snapshot:
   run `tools/convert_whisper_models.py` for the two whisper checkpoints
   (already done - they live in `.models/`), and copy your
   `~/.cache/modelscope/hub/iic/SenseVoiceSmall` folder into
   `packaging/inputs/sensevoice/` (the transportable snapshot).
4. From the repo root:
   ```
   py -3.10 packaging/build.py
   ```
5. Sanity-check the produced exe manually:
   - double-click -> flash "WhisperTrad ready · SenseVoiceSmall (...)"
   - pick `sensevoice` preset in Settings, dictate, confirm bilingual output
     `ok` from the right engine.

The build is **not** CI-automated (no runner with a GPU/CUDA environment).

## What the spec script does

- `collect_all()` for the `nvidia-*` pip packages (cuBLAS, cuDNN, cuNvrtc)
  and for `funasr`/`torch`/`torchaudio` hidden imports, so the frozen build
  finds the CUDA DLLs under `_internal/nvidia/...` — matching the
  frozen branch of `transcriber.nvidia_bin_dirs()`.
- Copies the bundled models into `_internal/model/`.
- Writes a fresh, normalised `settings.json` at the folder root with the
  `converter` key removed and `recording.device="default"`.
- Does **not** include the `.NET` shim (`WisprTrad.cs`) or any exe of it.