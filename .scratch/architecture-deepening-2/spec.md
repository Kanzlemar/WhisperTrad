# Spec — WhisperTrad Architecture Deepening Round 2 (control loop, chord, config, model, mic-test)

Status: ready-for-agent

## Problem Statement

The first architecture-deepening round (`transcriber`, `session`, `audio_io`, `paths`, `delivery` seams)
is verified on main. Round 2 targets the friction that remains, all of it in how the deepened modules are
*wired* today:

1. **The dictation control loop lives in `whispertrad.py` behind module globals.** `handle_event`,
   `_dispatch`, `_enter_locked` and 17 module-level globals wire the hook to gesture/session/bubble. The one
   adapter that matters (the keyboard hook) is testable only by rewriting six module globals in the test.
2. **The hotkey chord vocabulary is re-encoded in four modules.** The same virtual-key codes (0x5B/0x5C/0x11/0x10)
   and modifier flag names live in `settings.py` (`_HOTKEY_FLAGS`, `hotkey_match`), `hotkey_decision.py`
   (VK→flag tables), `settings_gui.py` (Qt↔VK capture tables), and `whispertrad.py` (`_hotkey_state` dict).
   Understanding one chord requires reading four files.
3. **The settings file is an ambient process-wide channel.** Every hotkey event cold-reads and re-parses
   `settings.json`; the atomic-save + transient-read retry machinery exists to keep those many readers
   coherent; `settings.py` freezes model paths at import time while `paths` recomputes per call; a stale
   `output_mode` key ships in the repo's own `settings.json` and is silently preserved forever by
   `_merge`'s unknown-key policy.
4. **"Which model runs" is split across five modules** (`settings` PRESETS/registry reads, `model_manager`
   catalog/registry mutations, `transcriber` routing, `model_hub` format detection, `whispertrad._warmup_models`),
   and the running app never imports `model_manager` or `model_hub` at all — model knowledge has no single owner.
5. **The mic-test re-implements the recorder's fallback ladder.** `settings_gui._MicTest` duplicates the
   WASAPI native-rate fallback + resample logic of `audio_io.Recorder.start` line for line; one change to the
   recording fallback policy must be made twice.

## Solution

Deepen five clusters, each behind one small interface, additive and behaviour-preserving:

1. **Dictation controller** — one deep module owns the hotkey state, the gesture→session→bubble framing,
   and the busy/paused rules; `whispertrad.py` keeps the Bubble (already deep) and becomes a wiring
   surface onto the controller. Tests feed synthetic key events through one interface.
2. **Hotkey chord module** — absorbs the chord facts: modifier VK tables, the match rule, the flag-state
   updater, and the Qt↔VK capture translation. `hotkey_decision` becomes its thin consumer; the Settings
   GUI's capture tables delete.
3. **Config store** — one module owns load/validate/subscribe/persist of the settings file behind a
   snapshot interface; the hook, warmup, session and GUI read the snapshot instead of parsing JSON per
   keydown. The file becomes an internal persistence adapter.
4. **Model resolution** — one module reachable by the running app resolves "given a preset or installed id
   → engine, source, label"; registry and catalog sit behind it; the transcriber consumes its output.
5. **Recording capture seam** — `audio_io` exposes the open/fallback/resample ladder behind one capability;
   `_MicTest` becomes a thin adapter over it and stops carrying the fallback policy.

No user-facing behaviour changes: gestures, presets, fallbacks, labels and save semantics behave the same.

## User Stories

1. As a developer, I want the keyboard hook's decision path to sit behind a controller interface that
   takes injected session/gesture/bubble adapters, so that handling a key event is testable without
   rewriting module globals.
2. As a developer, I want the hotkey chord facts (VK↔flag tables, match rule, capture translation) to live
   in one module, so that a chord change touches one file and the hook, decision module and capture UI
   cannot drift apart.
3. As a developer, I want the settings file read once and subscribed to, so that hotkey events stop
   reloading/parsing JSON from disk on every keystroke.
4. As a developer, I want settings validation to drop stale unknown keys on load, so that a misspelled
   legacy key like `output_mode` cannot ship forever in silence.
5. As a maintainer, I want model paths resolved at use-time, not frozen at import time, so that
   monkeypatching a path in tests (`paths.user_models_dir`) actually affects resolution.
6. As a developer, I want the running app to resolve "which engine runs for this preset" through the same
   module the Settings GUI uses, so that warmup, tray label and transcription routing cannot disagree.
7. As a developer, I want the Settings GUI's 錄音 test-mic to drive the same recording capability as
   dictation, so that the native-rate fallback policy lives once in `audio_io`.
8. As an end user, I want all five refactors behind the seams so that dictation, hotkey gestures, settings
   saves and model switching behave exactly as before.

## Implementation Decisions

- **Module `controller`** (new): small interface — feed a key event, get a swallow/ignore decision and
  side effects through injected adapters. Owns `_hotkey_state`, `_paused`, busy/pause rules, the gesture
  and session wiring, and the bubble framing that `whispertrad.py` currently scatters across
  `handle_event`/`_dispatch`/`_enter_locked`/`notify`. The hook (`hook_proc`) stays a thin Win32 adapter
  in `whispertrad.py` calling into the controller.
- **Module `hotkey_chord`** (new): pure data + rules, no settings import. Owns the modifier VK tables,
  `match(cfg, pressed, vk)`, the flag-state updater, and the Qt↔VK capture translation tables currently in
  `settings_gui.py`. `hotkey_decision` imports it instead of `settings`; `settings.hotkey_match` becomes a
  thin delegate (kept for the GUI) or moves behind `hotkey_chord` entirely.
- **Module `config_store`** (new): `start(path)` loads once; `get()` returns a validated snapshot;
  `notify_writers`/persist through one `save()` that reuses the existing atomic-replace machinery.
  `whispertrad.current_settings()`, `settings_gui` cold reads and `session`'s injected settings_getter all
  route through it. Import-time path freezing in `settings.py` (CT2_DIR/PRESETS) is removed — paths
  resolve at use-time through `paths`.
- **Module `model_resolution`** (new): the single resolver for preset/installed ids → (engine, source,
  label). `settings.preset_params`/`backend_label` become thin delegates (or move); `transcriber`,
  `_warmup_models` and the Settings GUI consume it. Registry storage/validation stays in `settings.py`
  per ADR-0004; only resolution consolidates.
- **`audio_io`**: add a capture capability (record N seconds through the fallback ladder) used by both
  `Recorder` and the mic-test adapter; `_MicTest` reduces to metre/playback presentation.
- Dependency order: hotkey chord (no deps) → controller (consumes chord + session/gesture seams) → config
  store (rewires cold-readers) → model resolution (consumes store snapshot) → recording seam (independent,
  GUI-side adapter only).

## Testing Decisions

- What makes a good test: assert external behaviour through the new module interfaces with injected
  fakes — never through real Win32, sounddevice, Qt or model loaders. The interface is the test surface.
- Modules under test: `hotkey_chord` (synthetic chord facts + match + capture translation, mirroring
  `test_hotkey_decision.py`); `controller` (fake session/gesture/bubble adapters, feed synthetic events,
  assert side effects + swallow; old `test_whispertrad.py` global-rewriting tests retire or shrink to the
  Bubble); `config_store` (tempdir + injected path, snapshot/subscribe/save semantics, stale-key drop;
  current `test_settings.py` stays green as the store reuses its machinery); `model_resolution`
  (tempdir registry fixtures resolving to engine/source/label); `audio_io` capture (fake InputStream,
  existing `test_audio_io.py` style).
- Prior art: `test_session.py` (injected adapters, orchestration through public methods) and
  `test_settings.py` (tempdir + injected file path).

## Out of Scope

- Any user-facing behavioural change to gestures, hotkey defaults, presets, conversion or delivery.
- Bubble rendering internals (ADR-0001, ADR-0003 keep it Win32 GDI and untouched).
- The Settings GUI look/feel (ADR-0002 qfluentwidgets stays).
- Model install/download/conversion mechanics (ADR-0004 untouched; only resolution consolidates).
- Removing `settings.hotkey_match` public names that external tooling may still call — delegates stay
  where a name is load-bearing.

## Further Notes

- Round 1 files (`paths`, `audio_io`, `transcriber`, `session`, `delivery`) are verified; do not
  re-deepen them — build on their seams.
- This spec reverses one documented philosophy deliberately (cold-read, no shared state) — tracked in
  the config-store ticket; the friction it buys (per-keydown JSON parse, retry loops, import-time freeze)
  justifies reopening it.
- No `CONTEXT.md` exists yet; the module names in this spec (controller, hotkey chord, config store,
  model resolution) are the primer for one, created lazily alongside this work.