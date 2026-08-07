# Spec — WhisperTrad Settings GUI

Status: ready-for-agent

## Problem Statement

WhisperTrad is an offline Windows voice-dictation tool (Ctrl+Win toggle: start recording, stop, transcribe English + Cantonese, convert to HK Traditional, paste into the focused window). Every behaviour-affecting knob is hardcoded as a module-level constant in the main app:

- The **hotkey** is hardcoded to Ctrl+Windows (VK_CONTROL + VK_LWIN), baked into the keyboard hook logic.
- The **recording** input uses the OS default device at a fixed 16 kHz sample rate.
- The **transcription model** is hardcoded to `small` on `device="cuda"`, `compute_type="float16"`.
- The **target language** is always auto-detected; there is no way to force Cantonese/English/Mandarin.
- The **Simplified→Traditional conversion** pipeline (OpenCC) is always on; there is no switch to turn it off (e.g. for pure English dictation).
- The **Python interpreter path** used to run the converter and the converter script location are hardcoded.

To change any of these, the user must edit Python source and restart. There is no GUI, no persisted user configuration, and no way to pick a recording device when several are present.

## Solution

Add a **Settings GUI** that reads and writes a shared JSON config file next to the app. The main app reads that file each time it acts (cold read) instead of trusting hardcoded constants, so most changes apply as soon as the next recording/transcribe/hotkey press. The GUI is opened from a system-tray menu on the existing main app.

New settings the user can configure from a GUI:

1. **Recording device** — pick one of the machine's input devices.
2. **Hotkey** — capture a new key combo (default Ctrl+Win) to replace the hardcoded one.
3. **Language** — keep auto-detect (default) or force a specific language (Cantonese / English / Mandarin).
4. **Simplify→Traditional conversion** — on/off toggle.
5. **Whisper model size** — tiny / base / small / medium.
6. **Compute device** — GPU / CPU (Internet connection not required; runtime rebuild of the compute backend).
7. **Python executable path** for the converter subprocess.

Already-configurable-but-baked-in values (sample rate, model size default, compute default) also move behind the settings file so the GUI can expose them.

When a change needs a restart to take effect (model swap, compute device, Python path), the app notifies the user and tells them restart is required. Settings that can apply live (device, language, conversion toggle) take effect on the next action without a restart. A hotkey change is applied immediately by rebuilding the keyboard hook.

## User Stories

1. As a user, I want to open a settings window from a tray icon, so that I don't have to edit source code to change how WhisperTrad behaves.
2. As a user, I want the settings window opened from the existing app's tray, so that I don't run a separate program.
3. As a user, I want to pick which microphone the app records, so that dictation uses the correct input device when several exist.
4. As a user, I want to change the dictation hotkey to a combo that suits me, so that it doesn't clash with another app.
5. As a user, I want the hotkey change to take effect immediately, so that I don't have to restart to use the new shortcut.
6. As a user, I want to keep language auto-detection on by default, so that mixed speech is handled without me choosing.
7. As a user, I want to force a specific language (Cantonese / English / Mandarin), so that transцcription is more accurate for a known dialect.
8. As a user who only dictates in English, I want to disable the Simplify→Traditional step, so that the conversion stage doesn't distort English output.
9. As an English-only user, I want the tool to skip conversion entirely and paste raw text, so that output is untouched.
10. As a user, I want to choose a smaller/faster model, so that it runs better on a weaker machine at the cost of accuracy.
11. As a user, I want to choose a larger/more accurate model, so that hard speech is transcribed more faithfully.
12. As a user, I want to run transcription on CPU instead of GPU, so that the app works without a CUDA-capable GPU.
13. As a user, I want to see when a setting I changed requires a restart, so that I understand why it didn't change immediately.
14. As a user, I want the app to tell me to restart before/after saving a restart-required setting, so that I know how to apply it.
15. As a user, I want my chosen settings to persist across app restarts, so that I don't redo the configuration every time.
16. As a user, I want settings to live in a human-readable file, so that I can back them up or edit them by hand.
17. As a user, I want the settings file to live next to the app, so that it's easy to find and portable with the app folder.
18. As a user, I want sensible defaults applied when the settings file is missing or incomplete, so that the app stays usable out of the box.
19. As a user, I want the app to keep working if I set an invalid value, falling back to a safe default, so that a bad edit doesn't crash it.
20. As a user, I want to see the list of available input devices named clearly, so that I pick the right one.
21. As a user, I want the model-size and compute-device pickers to reflect valid combinations, so that I don't pick something impossible.
22. As a user, I want the tray to open the settings window without disrupting recording in progress, so that configuration doesn't interrupt my flow.

## Implementation Decisions

### Modules
- **New: settings module** — the single shared source of truth for configuration. Owns the schema (defaults, valid values), the load/save/validation logic, and the migration of legacy hardcoded values into the first persisted file. Both the GUI and the main app import this module and call it cold-read each time — there is no shared in-memory state channel between GUI and main app after save.
- **New: settings GUI** — a PySide6 window presenting the settings to the user. Opened from a tray menu on the main app (tray menu data lives in main app as today). Reads the settings module, edits values, then saves back via the same module. On save it reports which change needs a restart.
- **Modified: main app** — replace hardcoded constants with calls into the settings module at each decision point:
  - Recorder uses the configured device id and sample rate.
  - Transcriber reads model size + compute device + language override from settings when (re)building.
  - The Chinese→Traditional step is skipped when the toggle is off, or when language override is non-Chinese.
  - The hotkey is read from settings instead of fixed combinations.
  The app communicates "restart required whereneeded" through the existing tray/balloon notify path, and it ignores taps while busy exactly as today.

### Settings schema (shape)
The config file is JSON. Keys are as defaults below; unknown keys are preserved but not consumed. `from a prototype` — the round-trip default is:
```
{
  "recording": {"device": "default", "sample_rate": 16000},
  "hotkey": {"ctrl": true, "alt": false, "shift": false, "win": true, "vk": 91},
  "language": "auto",              // auto | zh-CN | zh-TW | en...
  "convert_to_traditional": true,
  "model": {"size": "small", "device": "cuda", "compute_type": "float16"},
  "converter": {"python_exe": "<Py310 path>", "script": "converter.py"}
}
```
`device: "default"` means OS default. Valid model sizes: `tiny`, `base`, `small`, `medium`. Compute devices: `cuda`, `cpu`; compute_type derived (float16 on cuda/auto, int8/float32 on cpu). The hotkey shape captures modifier flags plus a base virtual-key. Settings not present take the defaults above, so an absent/empty file is equivalent to today's hardcoded factory arguably.

### Validation & defaults / safety
- Every read path is defensive: an invalid/missing value silently falls back to a mirror of the current hardcode (the factory default) and is logged — never crashes.
- The settings module is the *only* place that knows default values; the main app and GUI both ask it for the current effective value rather than duplicating constants.

### Apply semantics (per-field)
- **device, sample_rate, language, conversion toggle** → read fresh each recording/transcribe cycle. Cold-read works; no restart.
- **hotkey** → change calls a small "reinstall hotkey" operation inside the main app after save. Applies immediately.
- **model size, compute device, python path** → affect what is loaded / which subprocess command is run. Model is cached once it has loaded, so switching model or device requires a restart for the change to actually take. The GUI (or main app on startup) flags these as "restart required" via the existing tray/balloon path.

### GUI behaviour
- Rendered with PySide6; a modal concern-style window tied to the tray.
- Devices are enumerated from the recording backend at open-time and shown by friendly name.
- The hotkey is a capture-style field: click, then press the new combo; the app records the modifier set + base key and writes it back.
- Editing changes are not applied on each keystroke; they're saved as an explicit action (e.g. an Apply / close box), after which the main app notices and applies hotkey live or flags restart.

## Testing Decisions

- **Good test:** assert external behavior only through the settings module's public interface — not the GUI rendering, not tray pixels, not hook internals. Focus on: loading a default/absent file yields today's hardcoded behaviour; saving then reloading round-trips; invalid/partial values fall back to safe defaults instead of crashing; applied model/language/toggle decisions correspond to what the main app would read.
- **Module tested:** the settings module is the seam (single highest-point seam agreed with the user). The main app's public "apply" seams (read exit, model exit) are also covered where cheap (e.g. that enabling the toggle routes text through the converter, and disabling it passes text through untouched).
- **Prior art:** the repo currently has no automated tests and no test framework. This spec introduces the first. Start with a stdlib `unittest` (zero new runtime deps for a test harness that matches the no-framework codebase), with the settings module as a pure, I/O-free unit under test (inject the file path / a temp dir). Reference the existing scripted conventions, and the standalone `voice derived` as the only near-behaviour prior art — keep it as the manual live-check.

## Out of Scope

- Rewriting the shutter Win32 layered-window bubble / tray rendering in PySide6. The GUI is only for settings; the on-screen status is preserved.
- Localization of the GUI itself (single-language UI).
- Auto-update of models, model downloading from the GUI, or model provisioning.
- Persisting the app-notify on-startup settings; tray open/close animation polish.
- Migrating the separate C# WisprTrad shim (its Ctrl+V injection) onto the settings system; this spec targets the Python main app only.
- Changing audio session permissions, mic privacy setting, or elevation.

## Further Notes

- There is an unsaved working-tree diff on the main app (uncommitted GUI-to-set split and additions). The settings refactor should land on top of the current working tree, not the initial commit.
- The model/compute backend (ctranslate2 + faster-whisper) is cuda-flavored; CPU fallback needs an appropriate compute_type. CPU runs will be slower — acceptable, the GUI just needs to reflect the option.
- The one-seam decision keeps the whole feature testable through the settings module, so the highest-value tests are those that prove "app behaviour with settings X == hardcoded behaviour when X is the default."