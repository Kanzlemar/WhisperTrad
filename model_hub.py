# model_hub.py - the injectable hub backend for the 模型管理 install lifecycle.
#
# This is the ONLY piece of the feature that touches the outside world: it
# downloads repos for the 模型目錄 / custom repo installs and (for Whisper
# fine-tunes) converts them in-app to CTranslate2. It is injected into the
# model_manager (like the transcriber's engine loaders) so every test can fake
# it with local fixture copies — no network, no GPU.
#
# All heavy imports (huggingface_hub, transformers, ctranslate2) happen lazily
# inside methods; importing this module is stdlib-only.
import os
import shutil


def _file_name(entry):
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        return entry.get("rfilename") or entry.get("filename") or ""
    return getattr(entry, "rfilename", "") or ""


def _file_size(entry):
    if isinstance(entry, str):
        return 0
    if isinstance(entry, dict):
        size = entry.get("size")
    else:
        size = getattr(entry, "size", None)
    try:
        return max(0, int(size or 0))
    except (TypeError, ValueError):
        return 0


def _filter_duplicate_weights(files):
    """Skip pytorch_model*.bin when the repo also ships safetensors."""
    names = {_file_name(entry) for entry in files}
    if ("model.safetensors" not in names
            and "model.safetensors.index.json" not in names):
        return list(files)

    def is_pytorch_weight(name):
        return (name == "pytorch_model.bin.index.json"
                or (name.startswith("pytorch_model")
                    and name.endswith(".bin")))

    return [entry for entry in files
            if not is_pytorch_weight(_file_name(entry))]


class HubBackend:
    """The acquirer interface: plan a download and perform it."""

    def planned_size(self, spec):
        raise NotImplementedError

    def install(self, spec, dest_dir, progress=None, cancel=None):
        raise NotImplementedError


class HuggingFaceHub(HubBackend):
    """Default backend: Hugging Face snapshot downloads + in-app CT2 conversion.

    The two grey-zone pieces are injectable so the hub's own risky logic can
    run offline in tests: ``model_info`` (the HfApi sibling/byte listing),
    ``download_file`` (a single repo file -> local_dir) and
    ``convert_checkpoint`` (a staged HF snapshot -> CT2). The defaults are the
    real lazy imports; tests substitute whichever seam is under test and
    exercise everything downstream with fake file trees.
    """

    def __init__(self, user_dir=None, log=None, model_info=None,
                 download_file=None, convert_checkpoint=None):
        self._user_dir = user_dir
        self._log = log or (lambda msg: None)
        self._model_info = model_info or self._real_model_info
        self._download_file = download_file or self._real_download_file
        self._convert_checkpoint = convert_checkpoint or self._real_convert_checkpoint

    # ---- public ----
    def planned_size(self, spec):
        """Total bytes to fetch. Falls back to the curated spec size."""
        try:
            return self._model_info(spec["repo"]).get("total_bytes") \
                or spec.get("size_bytes")
        except Exception:
            return spec.get("size_bytes")

    def install(self, spec, dest_dir, progress=None, cancel=None):
        """Populate `dest_dir` with a loadable model checkpoint.

        Direct repos (CTranslate2 snapshots / SenseVoice) are snapshotted into
        `dest_dir` as-is. `convert` True (or a detected HF-format repo) stages
        the HF snapshot then converts to CT2. Raises ``RuntimeError`` with a
        user-facing message on any failure.
        """
        progress = progress or (lambda *a: None)
        repo = spec["repo"]
        engine = spec.get("engine")
        if engine == "funasr":
            self._download_repo(repo, dest_dir, progress, cancel)
            return
        convert = spec.get("convert")
        if convert is None:
            convert = self._needs_conversion(repo)
            self._log("repo %s: needs_conversion=%s" % (repo, convert))
        if convert:
            self._install_converted(repo, dest_dir, progress, cancel)
        else:
            self._download_repo(repo, dest_dir, progress, cancel)

    # ---- helpers ----
    def _real_model_info(self, repo):
        from huggingface_hub import HfApi
        info = HfApi().model_info(repo, files_metadata=True)
        total = sum((getattr(s, "size", None) or 0) for s in
                    (getattr(info, "siblings", None) or []))
        return {"siblings": info.siblings or [], "total_bytes": total}

    def _needs_conversion(self, repo):
        """ct2 when the repo ships CTranslate2 weights; transformers otherwise.

        Raises when the repo looks like neither Whisper family, so a custom
        install fails before downloading.
        """
        files = {_file_name(s)
                 for s in self._model_info(repo).get("siblings", [])}
        is_ct2 = ("model.bin" in files and "config.json" in files
                  and not any(f.endswith((".safetensors",
                                          "pytorch_model.bin")) for f in files))
        if is_ct2:
            return False
        is_hf = any(f.endswith((".safetensors", "pytorch_model.bin"))
                    for f in files)
        if is_hf:
            return True
        raise RuntimeError(
            "repo 唔似 Whisper 架構 (CTranslate2 或 openai-whisper), 裝唔到")

    def _cache_dir(self):
        base = self._user_dir
        if not base:
            import paths
            base = paths.user_models_dir()
        return os.path.join(base, ".hub-cache")

    def _real_download_file(self, repo, filename, dest_dir, cache_dir, on_byte):
        """Download one repo file into `dest_dir`, piping tqdm's byte updates
        into the accumulator (`on_byte`)."""
        from huggingface_hub import hf_hub_download
        from tqdm.auto import tqdm

        class _Bar(tqdm):
            def update(self, n=1):
                on_byte(n)
                return super().update(n)

        hf_hub_download(repo, filename, local_dir=dest_dir,
                        tqdm_class=_Bar, cache_dir=cache_dir)

    def _download_repo(self, repo, dest_dir, progress, cancel):
        info = self._model_info(repo)
        files = info["siblings"]
        if not files:
            raise RuntimeError("repo 搵唔到任何 file: " + repo)
        files = _filter_duplicate_weights(files)
        # Unknown total is 0 (never a file count): the UI shows an
        # indeterminate bar instead of a fake byte percentage.
        total = sum(_file_size(entry) for entry in files)
        if total <= 0:
            total = info.get("total_bytes") or 0
        acc = _Accumulator(total, progress, cancel)

        os.makedirs(dest_dir, exist_ok=True)
        cache_dir = self._cache_dir()
        for f in files:
            if cancel is not None and cancel.is_set():
                raise RuntimeError("已取消下載")
            self._download_file(
                repo, _file_name(f), dest_dir, cache_dir, acc.step)

    def _real_convert_checkpoint(self, staging, dest_dir):
        """Convert a staged HF-format snapshot into a CT2 checkpoint."""
        import transformers  # noqa: F401  (dependency gate: bundle ships it)
        from ctranslate2.converters import TransformersConverter

        copy_files = [f for f in ("preprocessor_config.json",
                                  "generation_config.json")
                      if os.path.isfile(os.path.join(staging, f))]
        os.makedirs(dest_dir, exist_ok=True)
        TransformersConverter(staging, low_cpu_mem_usage=True,
                              copy_files=copy_files or None
                              ).convert(dest_dir, force=True,
                                        quantization=None)

    def _install_converted(self, repo, dest_dir, progress, cancel):
        """Stage the HF snapshot, convert to CTranslate2, then tidy up."""
        cache_dir = self._cache_dir()
        staging = dest_dir + ".hfsrc"
        shutil.rmtree(staging, ignore_errors=True)
        try:
            self._download_repo(repo, staging, progress, cancel)
            progress(0, 0, "converting")
            self._convert_checkpoint(staging, dest_dir)
            progress(1, 1, "converting")
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            shutil.rmtree(cache_dir, ignore_errors=True)


class _Accumulator:
    """Turn per-file tqdm updates into a global byte-level progress stream.

    ``total`` is the repo's byte total, or 0 when unknown. Unknown totals are
    reported as 0 so callers never mistake a file count for bytes.
    """

    def __init__(self, total, progress, cancel):
        try:
            total = int(total or 0)
        except (TypeError, ValueError):
            total = 0
        self.total = total if total > 0 else 0
        self.progress = progress
        self.cancel = cancel
        self.done = 0

    def step(self, n):
        if self.cancel is not None and self.cancel.is_set():
            raise RuntimeError("已取消下載")
        try:
            n = int(n or 0)
        except (TypeError, ValueError):
            n = 0
        self.done = max(0, self.done + n)
        if self.total > 0:
            self.done = min(self.done, self.total)
        self.progress(self.done, self.total, "downloading")
