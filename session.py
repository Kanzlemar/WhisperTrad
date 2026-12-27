# session.py - the record->deliver lifecycle behind a small interface.
#
# Gesture events drive it: ``start_async()`` on press (the mic opens off the
# hook thread, so the session sits in ``opening`` until it lands),
# ``stop_and_deliver()`` at the end of a hold (or a locked-mode stop),
# ``stop_if_opening()`` for a release that arrives before the mic is ready,
# and ``discard()`` for a stray tap. The dependencies (recorder, transcriber,
# converter, deliver, notifier) arrive as injected adapters so the
# orchestration is unit-testable; the settings decisions it applies — the
# recording device/sample rate, whether to convert to Traditional, and the
# delivery mode — arrive as injected policy callables through the same seam.
# The tough global state it used to drag around now concentrates here.
import threading

import timing

IDLE = "idle"
OPENING = "opening"
RECORDING = "recording"


class Session:
    def __init__(self, recorder, transcriber, converter, deliver, settings_getter,
                 recording_params, should_convert=None, delivery_mode=None,
                 log=None, bubble=None, hide_bubble=None, wav_scratch="",
                 run_in_background=None, preview=None,
                 preview_interval_s=0.9, preview_window_s=12.0,
                 preview_min_s=0.6):
        self._recorder = recorder
        self._transcriber = transcriber
        self._converter = converter
        self._deliver = deliver
        self._get_settings = settings_getter
        self._recording_params = recording_params
        self._should_convert = should_convert
        self._delivery_mode = delivery_mode or (lambda cfg: "paste")
        self._log = log or (lambda msg: None)
        self._bubble = bubble or (lambda mode, text="", hold_s=0: None)
        self._hide_bubble = hide_bubble or (lambda: None)
        self._preview = preview
        self._preview_interval_s = preview_interval_s
        self._preview_window_s = preview_window_s
        self._preview_min_s = preview_min_s
        self._preview_stop = threading.Event()
        self._wav_scratch = wav_scratch
        self._run_in_background = run_in_background or self._default_background
        self.recording = False
        self.busy = False
        # Lifecycle (ADR-0007): idle -> opening -> recording. `recording` stays
        # the "audio is really being captured" flag so existing readers keep
        # their meaning; `state` adds the in-between the mic needs.
        self.state = IDLE
        self._state_lock = threading.Lock()
        self._open_token = 0
        # Only one open may be in flight: a second one racing the first would
        # share one Recorder, so the stale worker's cleanup could stop the
        # stream a newer press just opened.
        self._opening_in_flight = False

    @property
    def warming_up(self):
        """True while the transcriber is still preloading its model."""
        return bool(getattr(self._transcriber, "warming_up", False))

    @staticmethod
    def _default_background(fn):
        t = threading.Thread(target=fn, daemon=True)
        t.start()

    def start(self, token=None):
        """Open the mic. Returns False (with an error bubble) on failure.

        ``token`` is the open generation ``start_async`` owns. When a release
        cancelled that press while the stream was still opening, the token no
        longer matches, so the mic is closed again and ``recording`` is never
        published for a press the user already dropped: publishing it, even
        briefly, would let a later stop deliver an empty transcript (ADR-0007).
        """
        press = timing.current()   # this press, not whatever replaced it
        if self.busy:
            return False
        cfg = self._get_settings()
        device, sample_rate = self._recording_params(cfg)
        try:
            self._recorder.start(device=device, sample_rate=sample_rate)
        except Exception as e:
            self._log("RECORD START FAILED: " + repr(e))
            self._bubble("error", hold_s=2.5)
            timing.mark("start_failed")
            timing.finish(self._log, press)
            with self._state_lock:
                self.state = IDLE
            return False
        with self._state_lock:
            cancelled = token is not None and token != self._open_token
            if cancelled:
                self.state = IDLE
            else:
                self.state = RECORDING
                self.recording = True
        if cancelled:
            try:
                self._recorder.stop()
            except Exception:
                pass
            self._log("OPEN OVERTAKEN BY RELEASE - mic closed, press dropped")
            timing.mark("open_cancelled")
            timing.finish(self._log, press)
            return False
        self._log("REC_START")
        self._start_preview()
        return True

    def _start_preview(self):
        self._stop_preview()
        if self._preview is None:
            return
        if not hasattr(self._recorder, "snapshot_audio") \
                or not hasattr(self._transcriber, "transcribe_preview"):
            return
        stop_ev = threading.Event()
        self._preview_stop = stop_ev
        self._run_in_background(lambda: self._preview_loop(stop_ev))

    def _stop_preview(self):
        self._preview_stop.set()

    def _shape_text(self, text, language, cfg):
        if hasattr(self._converter, "shape"):
            return self._converter.shape(text, language or "", cfg)
        if self._should_convert and self._should_convert(cfg, language or ""):
            return self._converter.convert(text)
        return text

    def _preview_loop(self, stop_ev):
        last_progress = 0
        while not stop_ev.wait(self._preview_interval_s):
            if not self.recording or self.busy or stop_ev.is_set():
                return
            total = getattr(self._recorder, "total_samples", None)
            audio = self._recorder.snapshot_audio(
                max_seconds=self._preview_window_s)
            size = getattr(audio, "size", len(audio))
            rate = getattr(self._recorder, "sample_rate", 16000) or 16000
            # Compare against monotonic total_samples rather than the capped
            # rolling window length, or live preview freezes once recording
            # passes preview_window_s (e.g. stuck at 12s during a 40s take).
            progress = total if isinstance(total, int) and total > 0 else size
            if size < int(rate * self._preview_min_s) or progress == last_progress:
                continue
            last_progress = progress
            try:
                cfg = self._get_settings()
                transcript = self._transcriber.transcribe_preview(audio, cfg)
            except Exception as e:
                self._log("preview failed: " + repr(e))
                continue
            if stop_ev.is_set() or not self.recording or transcript is None:
                continue
            text = transcript.text or ""
            if text:
                text = self._shape_text(text, transcript.language or "", cfg)
            if not stop_ev.is_set() and self.recording and text:
                self._preview(text)

    def start_async(self, on_ready=None):
        """Start capturing without blocking the caller; True when one started.

        The open runs inside the low-level keyboard hook, so doing it inline
        means a slow mic delays every key event and can get the hook dropped by
        Windows. The session sits in ``opening`` until the worker lands (or
        until a release cancels it — see ``stop_if_opening``).
        """
        with self._state_lock:
            if self.busy or self.recording or self._opening_in_flight:
                return False
            self.state = OPENING
            self._opening_in_flight = True
            self._open_token += 1
            token = self._open_token

        def worker():
            ok = self.start(token=token)
            with self._state_lock:
                if not ok:
                    self.state = IDLE
                # cleared only after start() finished its cleanup: a retry
                # while the stream is still closing would share one Recorder
                self._opening_in_flight = False
            if ok and on_ready is not None:
                on_ready()

        self._run_in_background(worker)
        return True

    def stop_if_opening(self):
        """A release landed while the mic was still opening (ADR-0007).

        Treat it as a stray tap: cancel the open, keep no recording, and say so
        — instead of turning the queued release into a phantom "hold" that
        delivers an empty transcript.
        """
        with self._state_lock:
            if self.state != OPENING:
                return False
            self._open_token += 1
            self.state = IDLE
        self.recording = False
        self._stop_preview()
        self._log("RELEASE WHILE OPENING - dropping this press")
        self._bubble("error", text="咪高峰未開好 · 請再撳一次", hold_s=3)
        timing.mark("opening_release")
        timing.finish(self._log)
        return True

    def stop_and_deliver(self):
        """Stop, transcribe, convert, and deliver — one full dictation cycle."""
        if self.busy:
            return
        if self.state == OPENING:
            # Nothing was captured yet, so there is nothing to deliver: cancel
            # the press and say so rather than delivering an empty transcript
            # and leaving the late open unowned (ADR-0007).
            self.stop_if_opening()
            return
        self.recording = False
        self.busy = True
        self._stop_preview()
        with self._state_lock:
            self.state = IDLE
        self._log("REC_STOP, transcribing")
        self._bubble("processing")
        try:
            self._recorder.stop()
        except Exception as e:
            self._log("recorder stop failed: " + repr(e))
            self.busy = False
            self._bubble("error", hold_s=2.5)
            return

        def worker():
            try:
                cfg = self._get_settings()
                audio = None
                if hasattr(self._recorder, "get_audio"):
                    audio = self._recorder.get_audio()

                if audio is not None:
                    if getattr(audio, "size", len(audio)) == 0:
                        self._log("no audio captured")
                        self._bubble("error", hold_s=2.5)
                        return
                    audio_input = audio
                else:
                    if not self._recorder.save_wav(self._wav_scratch):
                        self._log("no audio captured")
                        self._bubble("error", hold_s=2.5)
                        return
                    audio_input = self._wav_scratch

                transcript = self._transcriber.transcribe(audio_input, cfg)
                backend = transcript.backend_label
                self._log("transcribed backend=%s lang=%s text=[%s]"
                          % (backend, transcript.language, transcript.text))
                if not transcript.text:
                    self._bubble("error", hold_s=2.5)
                    return
                text = transcript.text
                if hasattr(self._converter, "shape"):
                    text = self._converter.shape(text, transcript.language or "", cfg)
                    if text != transcript.text:
                        self._log("converted=[" + text + "]")
                elif self._should_convert and self._should_convert(cfg, transcript.language or ""):
                    text = self._converter.convert(text)
                    self._log("converted=[" + text + "]")
                used = self._deliver(text, self._delivery_mode(cfg))
                self._log("delivered mode=%s" % used)
                done_label = "已輸入" if used == "type" else "已貼入"
                self._bubble("done", text=done_label + " · " + backend, hold_s=1.8)
            except Exception as e:
                self._log("ERROR: " + repr(e))
                self._bubble("error", hold_s=3)
            finally:
                self.busy = False

        self._run_in_background(worker)

    def discard(self):
        """Stop and drop any recording without transcribing (a stray tap)."""
        self.recording = False
        self._stop_preview()
        with self._state_lock:
            self.state = IDLE
            self._open_token += 1     # also invalidate an in-flight open
        try:
            self._recorder.stop()
        except Exception:
            pass
        self._hide_bubble()
        timing.mark("discard")
        timing.finish(self._log)