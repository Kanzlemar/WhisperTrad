# 07 ??PyInstaller packaging script (`packaging/`)

**What to build:** One reproducible command produces a `WHISperTrad/` folder ??`WhisperTrad.exe` + `_internal/` + `settings.json` ??that runs on another Windows 11 + NVIDIA GPU machine with no Python installed. The script collects the CUDA DLLs (`collect_all` of `nvidia-*`), the funasr/torch hidden imports, the three bundled models under `_internal/model`, and excludes the `.NET` shim. CUDA libs and the sensevoice backend are verified manually on the produced exe.

**Blocked by:** 01, 02, 03, 05, 06.

**Status:** done (impl on branch Portable; needs manual build+run on a GPU machine)

- [ ] One command builds the folder (single exe + `_internal` + `settings.json`)
- [ ] `_internal` contains cuBLAS/cuDNN collected DLLs, torch/funasr importables, and the three bundled models
- [ ] `settings.json` sits at folder root with no `converter` key and device=`default`
- [ ] The built exe runs on a clean machine: double click, hotkey record, transcript, convert, paste works; `backend = sensevoice` preset verified
- [ ] The `.NET` WisprTrad shim is excluded from the artifact