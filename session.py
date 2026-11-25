# session.py - the record->deliver lifecycle behind a small interface.
#
# Gesture events drive it: ``start()`` on press, ``stop_and_deliver()`` at the
# end of a hold (or a locked-mode stop), ``discard()`` for a stray tap. The
# dependencies (recorder, transcriber, converter, deliver, notifier) arrive as
# injected adapters so the orchestration is unit-testable; the settings
# decisions it applies — the recording device/sample rate, whether to convert
# to Traditional, and the delivery mode — arrive as injected policy callables
# through the same seam. The tough global state it used to drag around now
# concentrates here.
import threading

import timing


class Session:
    def __init__(self, recorder, transcriber, converter, deliver, settings_getter,
                 recording_params, should_convert=None, delivery_mode=None,
                 log=None, bubble=None, hide_bubble=None, wav_scratch="",
                 run_in_background=None):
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
        self._wav_scratch = wav_scratch
        self._run_in_background = run_in_background or self._default_background
        self.recording = False
        self.busy = False

    @staticmethod
    def _default_background(fn):
        t = threading.Thread(target=fn, daemon=True)
        t.start()

    def start(self):
        """Open the mic. Returns False (with an error bubble) on failure."""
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
            timing.finish(self._log)
            return False
        self.recording = True
        self._log("REC_START")
        return True

    def stop_and_deliver(self):
        """Stop, transcribe, convert, and deliver — one full dictation cycle."""
        if self.busy:
            return
        self.recording = False
        self.busy = True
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
        try:
            self._recorder.stop()
        except Exception:
            pass
        self._hide_bubble()
        timing.mark("discard")
        timing.finish(self._log)