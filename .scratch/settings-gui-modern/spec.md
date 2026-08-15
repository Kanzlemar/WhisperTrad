# Spec — WhisperTrad GUI 現代化 + Tray/Spec 配套

Status: ready-for-agent

## Problem Statement

WhisperTrad 嘅 GUI 部分唔現代、而且有幾個功能空缺:

- **設定視窗**(`settings_gui.py`)係一個極簡 PySide6 form(`QFormLayout`),視覺上同 Win11 完全唔夾:冇主題系統、冇 sidebar navigation、冇「modern」質感。用戶想佢 Windows 11 Fluent 風格 + 系統 light/dark + 可揀 accent colour。
- **冇得開機自啟動** —— 想部機一登入就用,而家要人手開。
- **冇得試咪** —— 揀完 device 唔知收唔收到聲。
- **冇 backend/model 狀態顯示** —— 唔知而家用緊邊個模型、跑喺 GPU 定 CPU。
- **exe 開機彈 console 窗口**(`console=True`),而家仲冇任何退出入口(tray 右鍵得 Settings,唔 kill process 就關唔到 app)。

## Solution

將設定視窗用 **PyQt-Fluent-Widgets**(ADR-0002)重造做 Win11 Fluent sidebar 六頁:一般 / 錄音 / 熱鍵 / 語言 / 模型 / 外觀。加主題+accent 系統、開機自啟動、test mic、backend 狀態。配套改 tray 同 packaging:exe 改 `console=False`(唔彈 console)、tray 加「暫停錄音 / 開啟 Console / 退出」。Bubble 遷移 Qt 另開工作(ADR-0003),今期唔郁。

## User Stories

1. As a user, I want the settings window to look modern (Win11 Fluent) with a sidebar, so that the tool doesn't feel outdated next to the OS.
2. As a user, I want the settings window to follow my system light/dark theme by default, so that it matches the rest of Windows.
3. As a user, I want to override the theme (light/dark) and pick an accent colour, so that the GUI matches my preference.
4. As a user, I want my theme/accent choices to persist, so that I don't re-pick them every time.
5. As a user, I want a "start at login" checkbox, so that WhisperTrad launches when I log into Windows.
6. As a user, I want the checkbox to reflect whether the app actually starts at login, so that I can see its current state.
7. As a user, I want to test the chosen microphone, so that I can confirm it picks up sound before dictating.
8. As a user, I want a short test recording to show a live level metre, so that I can see the input volume.
9. As a user, I want the test take played back through the system default output, so that I can hear what was captured.
10. As a user, I want to see the current model/backend/device/compute-type in the settings window, so that I know what is loaded.
11. As a user, I want the app exe to launch without popping a console window, so that startup is clean.
12. As a user, I want a tray menu to open a console on demand, so that I can see live logs when something goes wrong.
13. As a user, I want a tray "pause" toggle, so that I can temporarily stop the hotkey triggering without quitting.
14. As a user, I want a tray "quit" action, so that I can fully exit the app without killing the process.
15. As a developer, I want the GUI kept standalone-runnable (`python settings_gui.py`), so that the dev loop stays intact.
16. As a developer, I want the settings GUI to stay free of a `transcriber` import, so that GUI threads never touch model loading.

## Implementation Decisions

- **Modules touched**: `settings.py` (new `ui` section), `settings_gui.py` (qfluentwidgets rework), `whispertrad.py` (tray menu, pause flag, AllocConsole, quit), `packaging/WhisperTrad.spec` (`console=False` + qfluentwidgets collection), new small `autostart` seam. ADR-0002 (qfluentwidgets) and ADR-0003 (bubble deferred) govern.
- **Settings schema**: `ui` section `{"theme": "system", "accent": "#22D2FF"}`. Valid themes: `system | light | dark`. Accent is a hex colour string. Unknown/invalid values fall back to defaults (existing `_merge`/`_validate` pattern). Accent default = bubble brand colour #22D2FF.
- **Start at login**: a HKCU Run-key entry (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`). Frozen builds write the exe path; dev builds write the python command. Implemented as a tiny injectable seam (fake registry accessors in tests). Checkbox initial state reflects the current Run-key state, not a stored bool.
- **Test mic**: opens a temporary `sounddevice.InputStream` through the currently-selected device for ~3s, shows a live RMS level metre, stops, then plays the take through the system default output (`sd.play`). Does not write a wav and does not disturb the existing `Recorder`.
- **Backend status label**: built inside `settings_gui.py` from `settings.py` helpers (`preset_label`, `preset_params`, `os.path.isabs`), never importing `transcriber`.
- **GUI language**: Cantonese labels across every page (matching the bubble labels and README).
- **Tray menu** (`whispertrad.py`): actions 設定 / 暫停錄音 (toggle; a module-level `_paused` flag consulted in `hook_proc` before the gesture fires) / 開啟 Console (`AllocConsole` + redirect `sys.stdout`/`sys.stderr` to the new console handle) / 退出 (sets a quit flag and posts `WM_QUIT` to the hotkey loop; tray icon stopped).
- **Packaging**: `console=False` on the EXE. Collect `qfluentwidgets` data/translations per its official PyInstaller guidance. Diagnostics continue to `app.log`; the tray 開啟 Console is an optional live view.
- **Hotkey capture**: the existing `HotkeyCapture` widget is preserved but restyled/contained within the qfluentwidgets 熱鍵 page.

## Testing Decisions

- **Good test**: pure, dependency-free logic and config resolution — never the Win32 hook, the qfluentwidgets rendering, `AllocConsole`, or the registry itself.
- **Modules tested**:
  - `settings.py` — `ui` section defaults/validation, round-trip, invalid theme/accent fallback (extend existing `test_settings.py`, stdlib `unittest`, temp-dir pattern).
  - New `autostart` seam — status/register/unregister against fake registry accessors; frozen vs dev command shapes.
  - Pause decision — the `hook_proc` guard extracted as a small pure function, tested on/off.
  - Backend-status label builder — pure function returning the expected label for known presets/devices.
- **Prior art**: `test_settings.py`, `test_session.py`, `test_gestures.py` — stdlib `unittest`, injected fakes, no GUI/Win32.

## Out of Scope

- Bubble migration to Qt (ADR-0003 — separate ticket).
- Draggable/clickable bubble interactions.
- An output-device picker for test-mic playback (system default only).
- A separate windowed/console dual exe (single exe + `AllocConsole` on demand).
- Auto-update, model download, signing/installer.

## Further Notes

- `settings.json` in the repo still carries the legacy `output_mode` key (`"type"`), which the code no longer reads (`delivery_mode` took over in `6587893`). The app currently runs `paste` regardless. Fixing this is a side bug worth folding into the settings rework (the GUI already saves `delivery_mode`; the stale file key will be dropped on next save).
- The settings GUI runs on a daemon QApplication thread from `whispertrad.py:open_settings_gui`; the rework must preserve that threading model and the single-window guard.
- `_HAS_PYSIDE` fallback in `settings_gui.py` must remain so importing the module never requires PySide6/qfluentwidgets at import time.

## Resolution

Fulfilled on `main` — the spec was written alongside the implementation and shipped without tickets. Every user story landed:

- **Fluent sidebar GUI** (`667b0ad`): `settings_gui.py` rebuilt on PyQt-Fluent-Widgets with the six-page sidebar (一般 / 錄音 / 熱鍵 / 語言 / 模型 / 外觀), `ui` section (`theme` system|light|dark, `accent`) with defaults/validation + round-trip/fallback tests, standalone `python settings_gui.py` run, no `transcriber` import (status built from `settings.backend_label`/`preset_params`), HotkeyCapture restyled inside the 熱鍵 page, Cantonese labels throughout.
- **Start at login** (`667b0ad` seam + `181fc4e` real switch): HKCU Run-key seam (`autostart.py`, fake-registry tests, frozen vs dev command) with the 一般-page toggle driving `apply_intent` on save; initial state reflects the applied registry state (`.scratch/autostart-switch`).
- **Test mic** (`667b0ad`): 3-second `InputStream` capture, live RMS metre on the 錄音 page, payback through the system default output; no wav, no `Recorder` disturbance.
- **Backend/model status** (`667b0ad`): `status_label` on the 模型 page shows the effective `backend_label(cfg)` (engine + device + compute type).
- **Windowed exe + tray** (`ae67230`): `packaging/WhisperTrad.spec` `console=False`; tray menu gains 暫停錄音 (module-level pause guard consulted by the hotkey path), 開啟 Console (`AllocConsole` + stdout/stderr redirect to the live console; diagnostics also go to `app.log`), and 退出 (posts `WM_QUIT` to the hotkey loop, stops the tray icon).
- **Side bug from Further Notes**: `delivery_mode` replaces `output_mode` in the save path; the stale `output_mode` key in the repo's `settings.json` is dropped on the next save.
- **Out-of-scope unchanged**: bubble stays Win32 layered (ADR-0003) — the Qt migration is untouched, as the spec carved out.