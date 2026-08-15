# Spec — model_hub tests through its interface (model hub tests)

Status: ready-for-agent

## Problem Statement

The model hub is the only module in the app that touches the network: it
downloads Hugging Face repos and runs the in-app CT2 conversion for the 模型
管理 install lifecycle. It has zero tests. The install-path tests that exist
use a FakeBackend that substitutes the entire hub, so the caller's choreography
is verified while the hub's own risky logic is not — the CT2-vs-HF detection
that decides the pipeline for a multi-gigabyte download, the staged
install-with-cleanup lifecycle, and the download accumulator's cancel
semantics. A wrong extension guess here means a broken install or a
wrong-format checkpoint on disk, and no test would notice.

## Solution

Test the hub through its own interface (`planned_size` / `install`) with the
network as the local-substitutable piece: a fake `_model_info` (sibling file
lists, no HfApi, no downloads) lets every conversion heuristic and lifecycle
step run in a unit test. The FakeBackend in the manager tests stays — it tests
the manager; the hub now gets its own honest suite.

## User Stories

1. As a developer, I want the CT2-vs-HF detection tested for every branch, so
   that a wrong guess — which decides a ~1.5 GB pipeline — is pinned.
2. As a developer, I want a repo that looks like neither Whisper family to
   raise the user-facing error, so that a bad custom-repo install fails before
   downloading.
3. As a developer, I want the direct-download path and the
   stage-convert-cleanup path both tested with fake file trees, so that the
   lifecycle (including cleanup after conversion) is pinned.
4. As a developer, I want the accumulator's cancel and overflow semantics
   tested, so that cancelling a download frees progress accounting.
5. As a developer, I want the hub's interface unchanged, so that the 模型管理
   page and the manager's FakeBackend keep working untouched.
6. As a user, I want installs to behave exactly as today, so that adding tests
   changes nothing but confidence.

## Implementation Decisions

- **Network knowledge becomes local-substitutable seams inside the hub**: the
  repo-info fetch (`_model_info` — HfApi sibling/byte listing) is injectable,
  defaulting to the real Hugging Face call. The download (`_download_file`) and
  conversion (`_convert_checkpoint`) adapters are equally injectable — the
  lifecycle tests substitute them so an install runs fully offline over fake
  file trees — and each defaults to its real lazy import. No test reaches past
  a seam into the hub's internals.
- **The hub's interface is the test surface**: `planned_size(spec)` and
  `install(spec, dest_dir, progress, cancel)` — the same seam the 模型管理
  page and the manager's FakeBackend cross. No test reaches into internals
  past this seam.
- **The manager's FakeBackend tests stay as-is**: they verify the manager's
  choreography; this spec adds the hub's own suite beside them, so the two
  test layers cross their respective seams.
- Lazy heavy imports (huggingface_hub, transformers, ctranslate2) stay lazy;
  the injected repo-info default is the only place a test could pull a network
  dependency, and it won't.

## Testing Decisions

- What makes a good test: fake sibling lists (CT2 files, safetensors,
  pytorch_model.bin, neither) → assert the detection branch; fake file trees →
  assert direct vs converted install and that the HF staging dir is cleaned
  after conversion; a fake progress/cancel pair → assert accumulator
  accounting and cancel. No network, no GPU, no real checkpoints.
- Modules under test: the hub's detection, install lifecycle, download
  accumulator, and error mapping (user-facing messages on failure).
- Prior art: `test_model_manager.py`'s FakeBackend fixture style and
  `test_transcriber.py`'s fake-engine pattern — the hub suite applies the same
  injected-fake discipline to the hub itself.

## Out of Scope

- Live-network or GPU tests (the suite must run offline).
- Any change to download/conversion behaviour, the curated catalog, or the
  registry (separate spec).
- The GUI's progress UI (already covered by the manager's fake-backend tests).

## Further Notes

- Identified in the 2026-08-15 architecture review (candidate 8): the deepest
  leaf of the newest feature (ADR-0004) is faked out of its own tests — the
  fake-seam pattern that makes every other module testable was applied to the
  caller but not to the one module whose logic is both risky and untested.
