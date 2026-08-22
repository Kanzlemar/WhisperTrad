# 01 — Model hub test suite through its interface

**What to build:** the model hub — the only network-touching module (HF repo downloads, in-app CT2 conversion) — gets an honest offline test suite through its own interface, proving which pipeline a repo gets and how an install lands on disk. The repo-info read becomes an injectable local-substitutable seam; tests substitute it (no HfApi, no downloads, no GPU) and exercise everything downstream with fake file trees: the CT2-vs-HF detection for every branch, the direct-download path, the stage-convert-cleanup lifecycle, the download accumulator's cancel and overflow accounting, and the user-facing error mapping for a repo that looks like neither family. The hub's interface and behaviour are unchanged, and the manager's existing fake-backend tests stay untouched.

**Blocked by:** None — can start immediately.

**Status:** resolved

## Answer

Implemented. `HuggingFaceHub` gains injectable adapters — `model_info` (the HfApi sibling/byte listing), `download_file` and `convert_checkpoint` — each defaulting to the real lazy import; `planned_size` / `install` and the manager's FakeBackend are untouched. New `test_model_hub.py` (16 tests, fully offline, no real checkpoints) pins every CT2-vs-HF detection branch (CT2 files / safetensors / pytorch_model.bin / neither), the neither-family user-facing error raised before any download, direct vs stage-convert-cleanup lifecycles on fake file trees (staging + `.hub-cache` cleaned after conversion and after a conversion failure), `planned_size` fallback on network error, and the download accumulator's cap-and-cancel accounting (including a cancel landing between sibling files stopping the install).

## Comments

- [x] Repo-info fetch injectable, defaulting to the real Hugging Face call; suite runs fully offline
- [x] CT2-vs-HF detection asserted for every branch (CT2 files, safetensors, pytorch_model.bin, neither)
- [x] Repo matching neither Whisper family raises the user-facing error before any download
- [x] Direct-download and stage-convert-cleanup lifecycles asserted with fake file trees, including cleanup after conversion
- [x] Accumulator cancel and overflow semantics asserted
- [x] Hub interface unchanged; manager's FakeBackend tests and GUI keep working untouched

- [x] Repo-info fetch injectable, defaulting to the real Hugging Face call; suite runs fully offline
- [x] CT2-vs-HF detection asserted for every branch (CT2 files, safetensors, pytorch_model.bin, neither)
- [x] Repo matching neither Whisper family raises the user-facing error before any download
- [x] Direct-download and stage-convert-cleanup lifecycles asserted with fake file trees, including cleanup after conversion
- [x] Accumulator cancel and overflow semantics asserted
- [x] Hub interface unchanged; manager's FakeBackend tests and GUI keep working untouched