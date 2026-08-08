# Spec — WhisperTrad Architecture Deepening (deep-module refactor)

Status: ready-for-agent

## Problem Statement

WhisperTrad is an offline voice-dictation app (Ctrl+Win gesture → record → transcribe → convert to HK Traditional → paste into the focused window). As it grew, behaviour concentrated in a 1,300-line monolith where the seams are module globals and the interfaces are as wide as the implementations:

- The "turn this wav into text" behaviour is implemented **three times**: the app's `transcribe_wav`, the `voice_pipe` spike's `WhisperTranscriber`, and the benchmark's `_run`. Each re-implements the same `funasr | whisper | auto` routing, the SenseVoice tag-stripping regex, the missing-CT2-dir fallback, and the whisper `IndexError→zh` retry. The routing is entirely untested; the last two commits shipped fixes for exactly these lines (auto-preset crash, dead-code routing bug).
- The **dictation pipeline** (stop → save → transcribe → conditionally convert → clipboard → paste → status bubble → busy flag) is a worker thread that reaches through global state (`STATE`, `_LAST_*` side-channels) to every dependency at once. It cannot be tested without a live mic, keyboard hook, and a real target window.
- **Audio-device knowledge** is duplicated: the app resolves ambiguous device names (WASAPI-preference rule) untested inside the monolith, while the Settings GUI enumerates `query_devices()` its own way to fill the dropdown. The `Recorder` is implemented twice.
- **Resource paths** are resolved independently in three places, and the portable-exe spec already needs a frozen-aware `resource_path()`.

## Solution

Deepen the existing thin behaviour into four small-interface modules, each testable through its own public interface with injected dependencies, following the repo's established cold-read, seam-first pattern. No user-facing behaviour changes; the same gestures, presets, fallbacks, and conversions behave the same afterwards — only the seams are added.

**Order of work:** Transcriber → Session → audio I/O → paths. Each earlier module unblocks the tests of the next.

## User Stories

1. As a developer, I want the transcription routing (funasr | whisper | auto) to live behind one seam, so that I fix the fallback/bounce/retry logic once, and the app, the voice-pipe spike, and the benchmark all consume the same behaviour.
2. As a developer, I want to test the routing through a fake engine, so that the `auto` English-bounce, the whisper `zh` retry, and the funasr→small fallback run as unit tests without a GPU or mic.
3. As a developer, I want the "which model served me" bookkeeping to be part of the transcription result, so that the bubble, tray and log labels all read one struct instead of reaching through globals.
4. As a developer, I want the model pool to be an internal detail, so that callers see `transcribe(path, cfg) → Transcript(text, language, backend_label)` and nothing else.
5. As a maintainer, I want the record→paste pipeline as a Session with injected adapters (recorder, transcriber, converter, paste/notifier), so that the orchestration — busy guard, no-audio, conditional convert — is a testable method rather than a worker-thread over globals.
6. As a developer, I want hold-to-talk and locked-mode-stop to terminate the same Session method, so that the two gesture paths can't drift into divergent orchestration.
7. As a developer, I want a fake-paste test for the pipeline, so that I can assert exactly one paste, a done-bubble, and the right label — with no OS machinery.
8. As a developer, I want the device resolution (name-match + WASAPI preference) as a pure function in an audio I/O module, so that it is unit-testable with a fake host-API list.
9. As a developer, I want the GUI device dropdown and the recorder to read the same device catalogue, so that the two views can't drift apart.
10. As a developer, I want a single `Recorder` implementation, so that `voice_pipe` and the main app don't each carry their own sounddevice wrapper.
11. As a developer, I want a `paths` module (root / settings file / wav scratch / log / models dir) with a frozen flag, so that the portable-exe packaging touches one place.
12. As an end user, I want the Ctrl+Win gestures (tap, hold-to-talk, double-tap lock) to behave exactly as today, so that the refactor introduces no behavioural surprise.
13. As an end user, I want the status bubble, tray, and log to keep showing the same states and attribution labels as before, so that feedback doesn't change.
14. As an end user, I want preset switching without restart to keep working, so that the deepening doesn't remove the cold-read settings convention.

## Implementation Decisions

- **Module `transcriber`** — the only public way to transcribe a wav under the current preset: new `transcribe(wav_path, cfg) → Transcript(text, language, backend_label)` and a `warmup(cfg)` helper. Whisper and SenseVoice become two small adapters behind it. The engine router, the model pool cache keyed by (source, device, compute_type), the tag/language handling, the `zh` retry, the CT2-missing→`small` fallback and the backend-label attribution all live behind the seam.
- **Module `session`**: the pipelined surface for a dictation. Small interface of `start()` / `stop_and_paste()` / `discard()`. Recorder, transcriber, converter-notifier and clipboard/paste arrive as injected adapters; the busy guard and no-audio error live inside. The old `_LAST_*`/`STATE` channels dissolve into session state read by bubble/tray/log in one place.
- **Module `audio_io`**: owns the seam between the app and sounddevice. `list_input_devices()` feeds both the GUI dropdown and the recorder; `resolve_device(configured)` is the pure WASAPI-preference name-resolution rule; one `Recorder` implementation. Deletes the duplicated recorder in `voice_pipe`.
- **Module `paths`**: single place for every runtime path with a `frozen` flag; mirrors `docs/SPEC-portable-exe.md`'s planned `resource_path()`. All modules call it rather than computing their own path.
- The three existing copies (`transcribe_wav`, `WhisperTranscriber`, `bench` engine runner) become thin calls into `transcriber`. `voice_pipe`'s recorder becomes a thin wrapper over `audio_io.Recorder`.
- The Settings module remains the single source of truth; no schema change (presets / hotkey / language / conversion flag / device all stay as-is).
- The converter (Simplified→HK Traditional) is untouched by this spec — it stays a Small adapter the session injects; whether it runs in or out of process is covered by `SPEC-portable-exe.md`.

## Testing Decisions

- What makes a good test: assert external behaviour only through the new modules' public interfaces — never through GUI pixels, the Win32 hook, real audio, or CUDA models. The routing, orchestration and resolution logic are pure decisions; they are where the bugs live.
- Modules under test: `transcriber` (fake whisper/SenseVoice adapters → assert routing, bounce, retry, fallback, and `backend_label`); `session` (fake recorder/paste/notifier → assert one paste, done-bubble, busy-guard, no-audio error); `audio_io` (fake host-API list → assert deterministic WASAPI preference); `paths` (fake layout + frozen flag → assert path resolution). Existing `settings` and `gestures` suites stay green.
- Prior art: `test_settings.py` (stdlib `unittest`, tempdir + injected file path, no runtime deps) and `test_gestures.py` (injected fake clock/scheduler, pure state-machine assertions) are the models; the new tests follow the same injected-fake, no-runtime-deps style.

## Out of Scope

- Any user-facing behavioural change (gestures, preset semantics, conversion rules, labels).
- Anything the refactor isn't about: GPU/audio engine performance, model accuracy, the win32 rendering internals of the bubble.
- The `.NET` Wispr Flow shim (`WisprTrad.cs`) — unchanged by this refactor.
- Shipping the frozen-aware packaging build (that's `docs/SPEC-portable-exe.md`); `paths` merely prepares it.
- Rewriting the bubble rendering or the GUI in another toolkit.

## Further Notes

- The two most recent fixes (auto routing crash, dead-code dictation bug) landed in exactly the Transcriber area — that's where the tests should focus.
- Landing order (Transcriber → Session → audio_io → paths) is additive; each commit keeps the suite green.
- No `CONTEXT.md` exists yet; the module names in this spec are the natural primer for one.