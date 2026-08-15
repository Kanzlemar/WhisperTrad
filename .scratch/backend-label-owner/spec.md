# Spec — Human-readable model string: one owner (backend label owner)

Status: ready-for-agent

## Problem Statement

The human-readable "which model is active" string is implemented twice: the
settings module's `backend_label` and the transcriber's `backend_detail` run the
same engine/source/device/compute-type formatting ladder, and two mirror test
suites assert identical strings. They already drift — the settings copy handles
`installed:` registry labels, the transcriber's doesn't. A label fix in one
module will not propagate to the other, and the transcriber keeps answering a
display question it has no business owning.

## Solution

The settings module — which already holds the vocabulary (preset, engine,
device, compute type via preset resolution) and which the GUI needs without
importing model-loading code — becomes the single owner of the configured-model
string. The transcriber's copy is deleted; its callers (tray title, warmup log,
ready notification) use the settings module's function. The transcriber keeps
only the *attribution* label that reports which engine actually served a given
transcript (that is result data, not configuration display).

## User Stories

1. As a developer, I want one implementation of the configured-model label, so
   that a label fix lands in one place and can't drift from a mirror copy.
2. As a developer, I want the settings GUI to read the label from the settings
   module, so that it never imports model-loading code just to display a
   string.
3. As a developer, I want the tray title, warmup log and ready notification to
   call the same function, so that every surface shows the same string.
4. As a developer, I want the transcriber's public surface to shrink by the
   display method, so that the module answers transcription questions only.
5. As a user, I want every label surface (tray, log, settings pages) to keep
   showing the same strings as today, so that the consolidation changes no
   visible text.
6. As a developer, I want one test file pinning the label strings, so that
   future format changes are reviewed in one place.

## Implementation Decisions

- **Settings module owns the configured-model label**: `backend_label(cfg)`
  (already present, already tested) is the single implementation. The
  `installed:` registry handling it has (via `preset_label`) is the canonical
  version; the transcriber's formatting-only variant is deleted.
- **Transcriber's `backend_detail` is removed**; callers in the main app
  (tray icon title, warmup logging, ready notification) switch to the settings
  module's function. The transcriber receives the settings module as a
  dependency, so it can still resolve preset facts for warmup without owning
  display formatting.
- **Attribution label stays in the transcriber**: the label carried by a
  transcription result (which engine actually served this dictation) is result
  data produced behind the transcription seam and is not part of this spec.
- One mirror test suite is deleted; the surviving suite keeps the canonical
  string assertions.

## Testing Decisions

- What makes a good test: assert the label function's output for each
  engine/preset branch with a temp cfg — external behaviour, no transcriber
  import, no model loading.
- Modules under test: the settings module's label function (the surviving
  suite, extended with the `installed:` branch it already handles) and the main
  app's wiring, which now calls the settings module for tray/warmup labels.
- Prior art: `test_settings.py` (stdlib unittest, tempdir + injected cfg).

## Out of Scope

- Changing any label text or the preset/engine vocabulary.
- The `Transcript` result label or anything behind the transcription seam.
- The registry ownership split (separate spec) — compatible with this one;
  both are about where display reads live.

## Further Notes

- Identified in the 2026-08-15 architecture review (candidate 4): the
  duplication is admitted in a docstring ("Mirrors Transcriber.backend_detail")
  and already divergent; the deletion test removes one full copy plus its
  mirror suite.
