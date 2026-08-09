# session.py - the record->paste lifecycle behind a small interface.
#
# Gesture events drive it: ``start()`` on press, ``stop_and_paste()`` at the
# end of a hold (or a locked-mode stop), ``discard()`` for a stray tap. The
# dependencies (recorder, transcriber, converter, paste, notifier) arrive as
# injected adapters so the orchestration is unit-testable; the tough global
# state it used to drag around now concentrates here.
import threading

import settings as settings_mod


class Session:
    def __init__(self, recorder, transcriber, converter, paste, settings_getter,
                 log=None, bubble=None, hide_bubble=None, wav_scratch="",
                 run_in_background=None, type_text=None):
        self._recorder = recorder
        self._transcriber = transcriber
        self._converter = converter
        self._paste = paste
        self._type_text = type_text
        self._get_settings = settings_getter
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
        device, sample_rate = settings_mod.recording_params(cfg)
        try:
            self._recorder.start(device=device, sample_rate=sample_rate)
        except Exception as e:
            self._log("RECORD START FAILED: " + repr(e))
            self._bubble("error", hold_s=2.5)
            return False
        self.recording = True
        self._log("REC_START")
        return True

    def stop_and_paste(self):
        """Stop, transcribe, convert, and paste — one full dictation cycle."""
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
                if not self._recorder.save_wav(self._wav_scratch):
                    self._log("no audio captured")
                    self._bubble("error", hold_s=2.5)
                    return
                transcript = self._transcriber.transcribe(self._wav_scratch, cfg)
                used = transcript.backend_label
                self._log("transcribed backend=%s lang=%s text=[%s]"
                          % (used, transcript.language, transcript.text))
                if not transcript.text:
                    self._bubble("error", hold_s=2.5)
                    return
                text = transcript.text
                if settings_mod.should_convert(cfg, transcript.language or ""):
                    text = self._converter.convert(text)
                    self._log("converted=[" + text + "]")
                if settings_mod.output_mode(cfg) == "type":
                    # Type mode: strip newlines so typing can never trigger
                    # Enter; paste mode leaves the text untouched.
                    text = text.replace("\r", "").replace("\n", "")
                    (self._type_text or self._paste)(text)
                    self._log("typed")
                    done_label = "已輸入"
                else:
                    self._paste(text)
                    self._log("pasted")
                    done_label = "已貼入"
                self._bubble("done", text=done_label + " · " + used, hold_s=1.8)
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