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

## Control loop & Hotkey handling

- **Dictation controller (聽寫控制器)**: the deep module (`DictationController` in
  `controller.py`) owning modifier state, hotkey matching rules, tap vs hold
  timing, and double-tap locked mode. The single seam between low-level OS key
  events (`handle_event`) and the dictation session orchestration.
- **Control loop (控制迴圈)**: the stateful pipeline that translates raw
  virtual-key down/up events into session actions (start recording, release-stop
  delivery, double-tap lock, tap discard, busy swallow).
- **Press (一次按壓)**: one Ctrl+Win press, from the hook's keydown to its
  visible outcome. Every press (locked-mode ones included) closes with one
  `T press …` line in `app.log`, carrying each capture segment (`timing.py`).
- **Opening (開啟中)**: the session state between the press and the mic being
  ready (`IDLE | OPENING | RECORDING`). Shown as the 「開啟咪高峰…」 text pill
  once the press has cleared the hold gate.
- **Hold gate (300 ms gate)**: the threshold a press must clear before the
  yellow recording bubble may appear; below it the press is a stray tap and
  must not flash a mic (ADR-0007).
- **Learned entry (學識嘅開法)**: the cached `{index, rate}` that an
  `open_capture` ladder learned for a device, so the next dictation opens the
  stream once instead of re-running the ladder (ADR-0006).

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
  (pause/resume the hotkey), 開啟 Debug Log (open the debug log viewer),
  咪高峰診斷 (one-shot host-API open-time measurement), 退出 (quit).
- **Mic diagnostic (咪高峰診斷)**: the tray action that opens the configured
  device once per host API (MME / DirectSound / WASAPI / WDM-KS) and logs each
  open + `stream.start()` time. One-shot by design: it never runs on the
  dictation path, and it does not feed the learn-once cache.
- **Pause**: the tray toggle that lets the hotkey stop triggering recording
  without quitting the app.
- **Debug log**: `app.log`, the single sink for every diagnostic — `log()`
  lines, redirected stdout/stderr (catches third-party library warnings), and
  unhandled-exception tracebacks via `excepthook`/`threading.excepthook`. The
  windowed build sets `console=False` (PyInstaller) and redirects
  stdout/stderr to it, so no console pops at startup and nothing `print()`s
  into the void. It rotates at 2 MB into `app.log.1` (exactly one previous
  file kept), so a latency report is not buried under several builds' lines.
- **Debug log viewer**: the Qt window opened from the tray's 開啟 Debug Log
  action. Loads the full `app.log` history on open, then live-tails new lines
  (auto-scroll follows unless the user scrolls up); copy + follow-the-tail
  toggle. Runs on the settings-GUI thread.
- **退出 (Quit)**: the tray action that posts `WM_QUIT` to the main message
  loop and stops the tray icon, so the process exits cleanly (unhooks the
  keyboard hook).

## 模型管理 (Model manager)

- **Model resolution (模型解析)**: the deep module (`model_resolution.py`) that
  owns "which model runs" — resolving preset ids and installed registry entries
  into engine, source path, device/compute types, display labels, and local
  checkpoint detection. Decoupled from configuration schema and persistence in
  `settings.py`.
- **模型管理 (Model manager)**: the Settings sidebar page where the user
  searches the model catalog, downloads models with live progress, and deletes
  installed ones. Distinct from the 模型 page, which only selects the active
  model.
- **模型目錄 (Model catalog)**: the bundled, curated list of installable
  models — each entry carries an id, engine family (whisper | funasr),
  Hugging Face repo, supported languages, size, and a description. The
  manager's search filters this list.
- **已安裝模型 (Installed model)**: a model checkpoint registered in
  `settings.json` under `model.installed`, resolving to a local directory.
  Bundled models are adopted into the registry on first run; newly downloaded
  models land in the writable models directory. _Avoid_: model file, weights
  (too narrow — the unit of management is the whole registered checkpoint).
- **語言→模型推薦表 (Language model shortlist)**: the curated per-language
  recommendation table behind the manager's language search; each language
  maps to a small set of suitable models with quality/speed/size trade-offs.
- **Preset**: a named selection in `model_resolution.PRESETS` / `settings.json`
  (`model.preset`) mapping an engine (`funasr` | `whisper` | `auto`) to a model
  source. Distinct from an installed model (the on-disk checkpoint): a preset
  may reference a bundled or an installed model. _Avoid_: model (ambiguous
  between preset and checkpoint).
- **可寫模型目錄 (Writable models dir)**: where downloaded checkpoints live —
  dev `.models/`, frozen build the `models/` folder next to the exe. Bundled
  models stay in the immutable bundle root and are only *adopted* into the
  registry, never copied.
- **自訂 repo 安裝 (Custom repo install)**: pasting a Hugging Face repo id in
  the 模型管理 page to install any Whisper-architecture model; runs
  snapshot → in-app CT2 conversion → registry registration.
- **In-app CT2 conversion**: bundled `transformers` + ctranslate2's
  `TransformersConverter` turn a HF-format Whisper checkpoint into a local
  CTranslate2 directory. This is what makes "re-download = identical model"
  possible for the bundled Cantonese fine-tunes.
- **模型刪除規則 (Model deletion rules)**: a user may delete any model,
  bundled included (the bundle is just pre-seeded state); the currently
  active preset and the very last remaining model are protected from
  deletion.
- **Floating status bubble (`bubble.py`)**: the always-on-top rounded indicator
  rendered at the screen bottom via a Win32 layered window (`WS_EX_LAYERED`),
  per-pixel alpha blending (`UpdateLayeredWindow`), 32bpp premultiplied BGRA DIB
  rasterization, and thread-safe snapshot rendering (`_BubbleSnap`).
- **Text shaping (`converter.py`)**: the unified text post-processing seam
  encapsulating language gating (`should_convert`), OpenCC `s2hk` conversion,
  and Cantonese colloquial phrase corrections (`POST_FIX`) behind a single
  `shape(text, language, cfg)` interface.