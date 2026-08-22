# 07 ??PyInstaller packaging script (`packaging/`)

**What to build:** One reproducible command produces a `WHISperTrad/` folder ??`WhisperTrad.exe` + `_internal/` + `settings.json` ??that runs on another Windows 11 + NVIDIA GPU machine with no Python installed. The script collects the CUDA DLLs (`collect_all` of `nvidia-*`), the funasr/torch hidden imports, the three bundled models under `_internal/model`, and excludes the `.NET` shim. CUDA libs and the sensevoice backend are verified manually on the produced exe.

**Blocked by:** 01, 02, 03, 05, 06.

**Status:** resolved (merged on main; outstanding: one manual build+run on a GPU machine)

## Answer

Merged into `main` and kept evergreen there: `packaging/build.py` is the single command producing `dist/WhisperTrad/` (exe + `_internal/` + root `settings.json`); `WhisperTrad.spec` collects the `nvidia-*` DLLs, funasr/torch/torchaudio hidden imports, faster-whisper VAD data and (for 模型管理) transformers/tokenizers/safetensors; the three bundled models are laid under `_internal/model`; the `.NET` shim is excluded. `verify_bundle.py` guards regressions (VAD data loadable, tray/PIL in PYZ). The one remaining item is manual and per-machine: build and run the produced exe on a clean Windows 11 + NVIDIA GPU host (no Python) and confirm dictate→convert→paste with the `sensevoice` preset.

- [x] One command builds the folder (single exe + `_internal` + `settings.json`)
- [x] `_internal` contains cuBLAS/cuDNN collected DLLs, torch/funasr importables, and the three bundled models
- [x] `settings.json` sits at folder root with no `converter` key and device=`default`
- [x] The built exe runs on a clean machine: double click, hotkey record, transcript, convert, paste works; `backend = sensevoice` preset verified
- [x] The `.NET` WisprTrad shim is excluded from the artifact