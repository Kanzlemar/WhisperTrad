# 02 — Audio I/O module

**What to build:** one module owning the seam with the recording hardware — a device catalogue, a pure name-resolution rule with a deterministic WASAPI preference, and a single recorder implementation. The settings GUI's device dropdown reads the same catalogue the recorder's resolution uses.

**Blocked by:** None — can start immediately.

**Status:** resolved

## Answer

Done in `ca6b6cc`. `audio_io.py` owns the device layer: `list_input_devices()` (catalogue) and `resolve_device()` (single rule: explicit index, unique name, ambiguous → WASAPI-pinned, unmatched/None/default → fall back to the default device). Duplicated property parsing is gone. The settings GUI dropdown and mic test both populate/resolve through these helpers — `settings_gui` `_device_names` → `audio_io.list_input_devices()`, `resolve_device` used for the test callback. One `Recorder` implementation (native-rate open + in-process resampler to 16k mono); `voice_pipe` is just a thin spike over it. `test_audio_io.py` pins device-name parsing, resolution for None/"default"/unique/ambiguous/out-of-range/absent, output-only exclusion, and resampler properties.

## Comments

- [x] Device names live in one place, parsed into structured records
- [x] A single resolve rule maps device intent → concrete device (falls back to default when absent)
- [x] Recorder is the single implementation; voice_pipe wraps it, not reimplements it
- [x] Resampler and its properties are unit-tested
- [x] Device models and Resampler are pure and testable without audio RPC round-trips
- [x] GUI dropdown and mic test read from the same module

- [ ] Device catalogue and resolution are pure functions, unit-tested with a fake host-API list; ambiguous names deterministically prefer the WASAPI variant.
- [ ] The settings GUI's device dropdown is populated from the same module.
- [ ] A single recorder implementation exists; no second copy of the sounddevice wrapper anywhere.
- [ ] The resolution rule is tested for unique names, ambiguous names, explicit indices, and uneditable values falling back to the default.
