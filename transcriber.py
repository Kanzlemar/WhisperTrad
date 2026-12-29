# transcriber.py - the one deep module for turning a wav into text.
#
# Everything a caller must know: ``transcribe(wav, cfg) -> Transcript`` and
# ``warmup(cfg)``. The engine router (funasr | whisper | auto), the model
# pool, tag/language handling, the zh retry, the missing-CT2 fallback and the
# "which engine served me" bookkeeping all live behind the seam. Whisper and
# SenseVoice are two small adapters selected by ``whisper_loader`` /
# ``sensevoice_loader`` (injectable so the routing is unit-testable).
import os
import re
import sys
import threading
import time

import model_resolution as default_resolver


class Transcript:
    """Result of a transcription: the text, detected/requested language, and
    which backend+preset served it (for the bubble / tray / log labels)."""

    __slots__ = ("text", "language", "backend_label", "backend_key", "preset")

    def __init__(self, text, language, backend_label, backend_key="", preset=""):
        self.text = text
        self.language = language
        self.backend_label = backend_label
        self.backend_key = backend_key
        self.preset = preset


def _map_sense_lang(cfg_lang):
    """Map WhisperTrad language setting -> SenseVoice language token."""
    if not cfg_lang or cfg_lang in ("auto", "yue", "en"):
        return cfg_lang or "auto"
    if cfg_lang.startswith("zh"):
        return "zh"
    return "auto"


def _map_whisper_lang(cfg_lang):
    """Map WhisperTrad language setting -> faster-whisper language code (None=auto)."""
    if not cfg_lang or cfg_lang == "auto":
        return None
    if cfg_lang.startswith("zh"):
        return "zh"
    return cfg_lang


_CUDA_COMPUTE_FALLBACKS = ("int8_float16", "float16", "int8_float32", "int8", "float32")


def resolve_compute_type(device, requested, supported_getter=None, log=None):
    """Validate ``requested`` against the runtime backend; fall back safely.

    When ``requested`` is ``"auto"`` (or empty), picks the most memory- and
    speed-efficient CUDA type supported on the current GPU (preferring
    ``int8_float16``). Older GPUs (e.g. Pascal GTX 10xx) lack fast native
    ``float16`` and reject ``int8_float16``, so querying
    ``ctranslate2.get_supported_compute_types`` keeps startup safe everywhere.
    """
    is_auto = not requested or requested == "auto"
    if device != "cuda":
        return "int8" if is_auto else requested
    try:
        if supported_getter is None:
            import ctranslate2
            supported_getter = ctranslate2.get_supported_compute_types
        supported = set(supported_getter("cuda"))
    except Exception:
        return "float16" if is_auto else requested
    if not is_auto and (not supported or requested in supported):
        return requested
    for candidate in _CUDA_COMPUTE_FALLBACKS:
        if candidate in supported:
            if log is not None:
                if is_auto:
                    log("compute_type auto -> %r on %s" % (candidate, device))
                else:
                    log("compute_type %r unsupported on %s; falling back to %r"
                        % (requested, device, candidate))
            return candidate
    return "float16" if is_auto else requested


def _strip_sense_tags(raw):
    """SenseVoice prepends <|lang|><|emotion|><|event|><|itn|> meta tags + a BOM."""
    if not raw:
        return ""
    return re.sub(r"<\|[^|]+\|>", "", raw).replace("\ufeff", "").strip()


def _sense_lang(raw):
    """Recover the detected language tag (e.g. <|yue|>) from SenseVoice output."""
    if not raw:
        return ""
    m = re.search(r"<\|([a-z]{2,3})\|>", raw)
    tag = (m.group(1) if m else "").lower()
    if tag == "en":
        return "en"
    if tag == "yue":
        return "yue"
    if tag.startswith("zh") or tag == "zh":
        return "zh-CN"
    return ""


def nvidia_bin_dirs():
    """CUDA DLL dirs (cuBLAS/cuDNN/nvrtc) to prepend to PATH at load time.

    Dev: the ``nvidia`` packages under the active environment's
    ``site-packages`` (``sys.prefix``), falling back to ``sys.base_prefix``
    in a venv that has no nvidia dirs of its own. A frozen PyInstaller build
    has no real site-packages, so the dirs resolve inside the bundle
    (``sys._MEIPASS``) where ``collect_all`` parked the DLLs.
    """
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None) \
            or os.path.dirname(os.path.abspath(sys.executable))
    else:
        base = os.path.join(sys.prefix, "Lib", "site-packages")
        candidates = [
            os.path.join(base, "nvidia", "cublas", "bin"),
            os.path.join(base, "nvidia", "cudnn", "bin"),
            os.path.join(base, "nvidia", "cuda_nvrtc", "bin"),
        ]
        if sys.base_prefix != sys.prefix and not any(
                os.path.isdir(d) for d in candidates):
            base = os.path.join(sys.base_prefix, "Lib", "site-packages")
    return [
        os.path.join(base, "nvidia", "cublas", "bin"),
        os.path.join(base, "nvidia", "cudnn", "bin"),
        os.path.join(base, "nvidia", "cuda_nvrtc", "bin"),
    ]


class Transcriber:
    def __init__(self, resolver=None, whisper_loader=None, sensevoice_loader=None,
                 log=None, settings=None):
        cand = resolver or settings or default_resolver
        if not hasattr(cand, "preset_params"):
            cand = default_resolver
        self._resolver = cand
        self._log = log or (lambda msg: None)
        self._whisper_models = {}   # (source, device, compute_type) -> model
        self._no_lang_detect = set()  # model keys whose auto-detect hit IndexError
        self._sensevoice = None
        # Startup warms models on a background thread while a dictation can
        # hit the same pool mid-load; the lock makes one load win and the
        # other caller share it (double-checked below).
        self._pool_lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._warming_lock = threading.Lock()
        self._warming_count = 0
        self._whisper_loader = whisper_loader or self._default_whisper_loader
        self._sensevoice_loader = sensevoice_loader or self._default_sensevoice_loader

    # ---- default adapters (real models) ----
    def _default_sensevoice_loader(self):
        from funasr import AutoModel
        local = self._sensevoice_dir()
        if local:
            self._log("SenseVoice loading from local snapshot: " + local)
            return AutoModel(
                model=local, disable_update=True,
                device="cuda", dtype="float16")
        if getattr(sys, "frozen", False):
            raise FileNotFoundError(
                "SenseVoice checkpoint not installed yet — open Settings → "
                "模型管理 to download it (the bundle ships no models)")
        return AutoModel(
            model="iic/SenseVoiceSmall", trust_remote_code=True,
            device="cuda", dtype="float16", disable_update=True)

    def _sensevoice_dir(self):
        """Local SenseVoice snapshot under the models dir, or "" if absent."""
        import paths
        candidates = (os.path.join(paths.user_models_dir(), "sensevoice"),
                      os.path.join(paths.models_dir(), "sensevoice"))
        for d in candidates:
            if os.path.isdir(d):
                return d
        return ""

    def _default_whisper_loader(self, source, device, compute_type):
        for _d in nvidia_bin_dirs():
            if os.path.isdir(_d):
                os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")
        from faster_whisper import WhisperModel
        model_src = self._resolver.resolve_whisper_source(source)
        if model_src != source:
            self._log("CT2 weights missing at %s, falling back to faster-whisper small — "
                      "run tools/convert_whisper_models.py %s to fix"
                      % (source, os.path.basename(source)))
        effective = resolve_compute_type(device, compute_type, log=self._log)
        return WhisperModel(model_src, device=device, compute_type=effective)

    # ---- model pool ----
    def _get_whisper(self, source, device, compute_type):
        key = (source, device, compute_type)
        model = self._whisper_models.get(key)
        if model is not None:
            return model
        with self._pool_lock:
            model = self._whisper_models.get(key)
            if model is None:
                model = self._whisper_loader(source, device, compute_type)
                self._whisper_models[key] = model
        return model

    def _get_sensevoice(self):
        if self._sensevoice is not None:
            return self._sensevoice
        with self._pool_lock:
            if self._sensevoice is None:
                self._sensevoice = self._sensevoice_loader()
        return self._sensevoice

    # ---- labels ----
    def _whisper_label(self, source):
        if isinstance(source, str) and os.path.isabs(source):
            pid = self._resolver.preset_for_source(source)
            if pid:
                return self._resolver.preset_label(pid)
            return "Whisper " + os.path.basename(source).replace("-", " ")
        return "Whisper " + str(source)

    # ---- engines ----
    def _transcribe_whisper_unlocked(self, audio, cfg, source, model,
                                     preview=False):
        _, _, device, compute_type = self._resolver.preset_params(cfg)
        model_key = (source, device, compute_type)
        kwargs = {"vad_filter": True}
        if preview:
            # Greedy single pass prevents partial mid-word previews from
            # triggering faster-whisper's default 6-temperature x best_of=5
            # fallback spiral while holding _infer_lock.
            kwargs["beam_size"] = 1
            kwargs["temperature"] = 0.0
        model_cfg = cfg.get("model") if isinstance(cfg, dict) else None
        prompt = (model_cfg or {}).get("initial_prompt") or ""
        hotwords = (model_cfg or {}).get("hotwords") or ""
        if isinstance(prompt, str) and prompt.strip():
            kwargs["initial_prompt"] = prompt.strip()
        if isinstance(hotwords, str) and hotwords.strip():
            kwargs["hotwords"] = hotwords.strip()
        lang = _map_whisper_lang(cfg.get("language") if isinstance(cfg, dict) else None)
        if lang is None and model_key in self._no_lang_detect:
            lang = "zh"
        if lang is not None:
            kwargs["language"] = lang
        t0 = time.perf_counter()
        try:
            segments, info = model.transcribe(audio, **kwargs)
        except IndexError:
            if lang is not None:
                raise
            # Some Cantonese fine-tunes carry no standard language tokens, so
            # auto-detection returns an empty list; remember it and force zh so
            # later dictations skip the wasted failing call.
            self._no_lang_detect.add(model_key)
            self._log("whisper language auto-detect failed, retrying with zh")
            kwargs["language"] = "zh"
            segments, info = model.transcribe(audio, **kwargs)
        text = "".join(seg.text for seg in segments).strip()
        infer_ms = (time.perf_counter() - t0) * 1000.0
        if preview and infer_ms >= 1500.0:
            self._log("preview slow infer=%.0fms len=%d" % (infer_ms, len(text)))
        elif not preview:
            self._log("whisper infer=%.0fms lang=%s" % (infer_ms, info.language))
        return Transcript(text, info.language, self._whisper_label(source),
                          backend_key="whisper", preset=self._whisper_label(source))

    def _transcribe_whisper(self, audio, cfg, source):
        _, _, device, compute_type = self._resolver.preset_params(cfg)
        if source is None:
            source = self._resolver.engine_fallback_source()
        source = self._resolver.resolve_whisper_source(source)
        if isinstance(source, str) and os.path.isabs(source) \
                and not os.path.isdir(source):
            # The configured checkpoint is gone (deleted out-of-band); let the
            # router fall back to bundled SenseVoice instead of dying.
            raise FileNotFoundError("whisper checkpoint missing at " + source)
        model = self._get_whisper(source, device, compute_type)
        t_wait = time.perf_counter()
        with self._infer_lock:
            wait_ms = (time.perf_counter() - t_wait) * 1000.0
            if wait_ms >= 100.0:
                self._log("whisper lock_wait=%.0fms" % wait_ms)
            return self._transcribe_whisper_unlocked(audio, cfg, source, model)

    def _transcribe_funasr_unlocked(self, audio, cfg, model):
        lang = _map_sense_lang(cfg["language"])
        res = model.generate(input=audio, language=lang, use_itn=True)
        raw = res[0]["text"] if res and res[0].get("text") else ""
        text = _strip_sense_tags(raw)
        detected = _sense_lang(raw)
        if not detected:
            requested = cfg["language"]
            detected = requested if requested != "auto" else ""
        return Transcript(text, detected, "SenseVoice",
                          backend_key="sensevoice", preset="SenseVoice")

    def _transcribe_funasr(self, audio, cfg):
        model = self._get_sensevoice()
        with self._infer_lock:
            return self._transcribe_funasr_unlocked(audio, cfg, model)

    def transcribe_preview(self, audio, cfg):
        """Best-effort non-blocking preview pass using only an already-loaded model.

        Returns ``None`` if warming up, no model is loaded yet, or inference is
        already busy (so previews never trigger cold loads or queue behind the
        final stop-and-deliver pass).
        """
        if self.warming_up:
            return None
        if not self._infer_lock.acquire(blocking=False):
            return None
        try:
            engine, source, device, compute_type = self._resolver.preset_params(cfg)
            if engine in ("funasr", "auto"):
                if self._sensevoice is None:
                    return None
                return self._transcribe_funasr_unlocked(
                    audio, cfg, self._sensevoice)
            if source is None:
                source = self._resolver.engine_fallback_source()
            source = self._resolver.resolve_whisper_source(source)
            model = self._whisper_models.get((source, device, compute_type))
            if model is None:
                return None
            return self._transcribe_whisper_unlocked(
                audio, cfg, source, model, preview=True)
        except Exception:
            return None
        finally:
            self._infer_lock.release()

    # ---- public interface ----
    def transcribe(self, audio, cfg):
        """Transcribe audio (wav path or in-memory numpy array) through the configured preset -> a Transcript."""
        engine, source, device, compute_type = self._resolver.preset_params(cfg)
        if engine == "funasr":
            try:
                return self._transcribe_funasr(audio, cfg)
            except Exception as e:
                self._log("funasr failed, falling back to whisper: "
                          + repr(e))
            return self._transcribe_whisper(audio, cfg,
                                            self._resolver.engine_fallback_source())
        if engine == "auto":
            # SenseVoice is fast + good for Cantonese; route English to Whisper.
            try:
                transcript = self._transcribe_funasr(audio, cfg)
                if transcript.language.startswith("en") and transcript.text:
                    self._log("auto: en detected, routing to whisper")
                    try:
                        return self._transcribe_whisper(
                            audio, cfg, self._resolver.engine_fallback_source())
                    except FileNotFoundError as e:
                        self._log("auto: en whisper unavailable, keeping "
                            "SenseVoice: " + str(e))
                        return transcript
                return transcript
            except Exception as e:
                self._log("auto funasr failed: " + repr(e))
            return self._transcribe_whisper(
                audio, cfg, self._resolver.engine_fallback_source())
        try:
            return self._transcribe_whisper(audio, cfg, source)
        except FileNotFoundError as e:
            # The configured whisper model is gone (deleted out-of-band):
            # fall back to bundled SenseVoice so dictation never dies.
            self._log("whisper model unavailable, routing to SenseVoice: "
                      + str(e))
            return self._transcribe_funasr(audio, cfg)

    @property
    def warming_up(self):
        """True while ``warmup()`` is actively preloading a model."""
        with self._warming_lock:
            return self._warming_count > 0

    def warmup(self, cfg):
        """Preload the active preset's model(s) so the first dictation skips
        the cold-load cost. Runs synchronously; callers decide the thread."""
        with self._warming_lock:
            self._warming_count += 1
        try:
            engine, source, device, compute_type = self._resolver.preset_params(cfg)
            if engine == "funasr":
                self._log("warmup: loading SenseVoice ...")
                self._get_sensevoice()
                self._log("warmup: SenseVoice ready")
            elif engine == "auto":
                self._log("warmup: loading SenseVoice + whisper ...")
                self._get_sensevoice()
                self._get_whisper(self._resolver.engine_fallback_source(),
                                  device, compute_type)
                self._log("warmup: SenseVoice + whisper ready")
            else:
                label = self._resolver.preset_label(cfg["model"]["preset"])
                self._log("warmup: loading %s ..." % label)
                self._get_whisper(source, device, compute_type)
                self._log("warmup: %s ready" % label)
        finally:
            with self._warming_lock:
                self._warming_count -= 1
