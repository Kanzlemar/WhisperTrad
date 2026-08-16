# 02 �X Frozen-aware CUDA DLL resolution

**What to build:** The transcriber can find the cuBLAS/cuDNN/cuda_nvrtc DLLs it puts on PATH both in dev (from site-packages/nvidia/...) and in a frozen build (from the model + DLL dir inside the bundle). No more hard dependence on sys.base_prefix existing.

**Blocked by:** None.

**Status:** resolved (verified on main)

## Answer

Implemented and present on `main` (branch already merged). `transcriber.nvidia_bin_dirs()` branches on `sys._MEIPASS` to a bundled `nvidia/{cublas,cudnn,cuda_nvrtc}/bin` under `_internal`, and keeps the dev `site-packages/nvidia/...` path otherwise. `test_transcriber.py` pins both dir sets with fake frozen/dev layouts, no CUDA needed.

- [x] _NVIDIA_BINS resolution branches on sys.frozen to a bundled _internal-relative DLL dir
- [x] Dev path (sys.base_prefix/Lib/site-packages/nvidia/...) unchanged when not frozen
- [x] Small pure seam (testable without CUDA) that returns the right dir for fake frozen / dev layouts
