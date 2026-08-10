# Glossary

Terms used across the WhisperTrad docs and design notes.

- **Bubble**: the always-on-top, borderless, rounded floating status pill
  (`Bubble` class in `whispertrad.py`). Shows recording / processing / locked /
  error / done / text states purely via colour + animation (Wispr-Flow style).
- **BODY**: side length of the bubble's icon-box square, px.
- **ICON**: draw size of the centred glyph (mic / check / bolt), px.
- **SHADOW**: soft drop shadow padding around the body, px.
- **ring_off**: per-frame offset (px) at which the pulsing halo is drawn around
  the body in recording / processing / locked states.

## GUI modernisation (ADR-0002 / ADR-0003)

- **Settings GUI**: the PySide6 settings window (`settings_gui.py`). Modernised
  with `qfluentwidgets`: a Win11 Fluent sidebar, six pages (一般 / 錄音 / 熱鍵 /
  語言 / 模型 / 外觀), theme + accent support.
- **Sidebar pages**: 一般 (General - start-at-login), 錄音 (Recording - device,
  test mic), 熱鍵 (Hotkey), 語言 (Language), 模型 (Model), 外觀 (Appearance -
  theme + accent).
- **Theme**: the settings GUI's `light` / `dark` / `system` (AUTO) appearance,
  from the `ui.theme` key. Default follows the OS.
- **Accent**: the user-pickable UI accent colour, from the `ui.accent` key.
  Default #22D2FF, the bubble's existing brand colour (ADR-0002).
- **Start at login**: a checkbox on the 一般 page that registers/unregisters the
  app with Windows startup via the HKCU Run key, so the app (with no console)
  launches at logon.
- **Test mic**: a 錄音-page button that records ~3s through the chosen device,
  shows a live level metre, and plays the take back through the system default
  output.
- **Tray menu**: the pystray right-click menu. Actions: Settings, 暫停錄音
  (pause/resume the hotkey), 開啟 Console (open a live console via
  `AllocConsole`), 退出 (quit).
- **Pause**: the tray toggle that lets the hotkey stop triggering recording
  without quitting the app.
- **App console**: the console window. Modernised build sets it `console=False`
  (PyInstaller), so no console pops at startup; the tray's 開啟 Console action
  allocates a live one at runtime. Diagnostics also always go to `app.log`.