# Spec — 隱藏開機 console + Tray 開啟 Debug Log viewer

Status: ready-for-agent

## Problem Statement

每次打開 App,個 console window 都會彈出嚟喺桌面(`packaging/WhisperTrad.spec`
`console=True`, dev 用 `python.exe whispertrad.py` 都係),好煩。但唔開 console
又冇得睇 debug log:而家啲 diagnostic 散落喺兩度——

- `log()`(`whispertrad.py`)寫落 `app.log`,呢啲先係真正嘅診斷記錄
- `_warmup_models()` 同 `main()` 啲 `print()` 淨係去 stdout,**唔落 app.log**
- 撞 unhandled exception,windowed build 下 traceback 去咗 stderr,**冇人睇到**

而家 tray menu 得一個 "Settings",冇任何 console/log 入口,退出都要人手 kill
process。`docs/glossary.md` 原本寫低嘅設計係「開啟 Console (live console via
`AllocConsole`)」——已決定唔用,改為自訂 Qt log viewer。

## Solution

- 打包做 **windowed** exe(`console=False`),開 App 唔再彈任何 cmd window。
- 所有 diagnostic 統一落 `app.log`:`sys.stdout` / `sys.stderr` redirect 去
  `app.log`(dev 同 build 一致),warmup / startup banner 改行 `log()`,
  加 `sys.excepthook` + `threading.excepthook` 將 unhandled traceback 寫落
  `app.log`。
- Tray menu 擴張做四項:設定 / **暫停錄音**(toggle)/ **開啟 Debug Log** /
  **退出**。暫停 = hotkey 失效;退出 = 向 main loop 投 `WM_QUIT` 乾淨收工。
- 「開啟 Debug Log」喺既有 Qt thread(settings GUI 個 loop)開一個
  **Debug log viewer**:read-only `QPlainTextEdit`,開嗰陣載入晒成個 `app.log`
  歷史,然後實時 tail 新行(auto-scroll 跟尾,scroll 上咗去就停跟),有 Copy
  掣。單例,唔會開兩隻。

## User Stories

1. As a user, I want the app to start without popping a console/cmd window, so that my desktop stays clean.
2. As a user, I want the packaged exe to be windowed (`console=False`), so that double-clicking it never opens a console.
3. As a user, I want the dev launcher to behave the same way (stdout/stderr redirected), so that dev and shipped builds don't diverge.
4. As a user, I want every diagnostic the app produces to land in `app.log`, so that nothing is only visible in a vanished console.
5. As a user, I want model-preload progress (warmup prints) written to `app.log`, so that startup is diagnosable without a console.
6. As a user, I want the "WhisperTrad running / model / hook" startup banner written to `app.log`, so that I can confirm the app came up.
7. As a user, I want unhandled exceptions (main thread and worker threads) recorded in `app.log`, so that crashes are not invisible.
8. As a user, I want third-party stdout/stderr (torch/cuDNN warnings) captured into `app.log`, so that library-level diagnostics are visible.
9. As a user, I want to right-click the tray icon and see a menu, so that I can access app controls without a window.
10. As a user, I want a "開啟 Debug Log" tray action, so that I can open a log viewer at any time.
11. As a user, I want the log viewer to show the entire `app.log` history when it opens, so that past events are visible even though no console was ever open.
12. As a user, I want the log viewer to live-tail new lines, so that I can watch the app as it runs.
13. As a user, I want the log viewer to auto-scroll to the newest line, so that I don't have to chase the tail manually.
14. As a user, I want the log viewer to stop auto-scrolling once I scroll up, so that I can read history without being yanked back down.
15. As a user, I want a Copy button in the log viewer, so that I can share a log excerpt (e.g. an error) with someone.
16. As a user, I want a "暫停錄音" tray toggle, so that I can temporarily disable the hotkey without quitting.
17. As a user, I want the pause toggle to show current state (暫停錄音 ↔ 恢復錄音), so that I know whether the hotkey is live.
18. As a user, I want a "退出" tray action, so that I can quit the app cleanly without killing the process.
19. As a user, I want quitting to unhook the keyboard hook and close the tray icon, so that no ghost hook or icon is left behind.
20. As a developer, I want the log viewer to run on the existing settings-GUI Qt thread, so that the main process never imports PySide6 directly.
21. As a developer, I want a single-instance guard on the log viewer, so that repeated tray clicks don't stack windows.
22. As a developer, I want the viewer to keep working if the GUI libs are unavailable (log the failure), so that the app doesn't crash without PySide6.

## Implementation Decisions

- **Modules touched**: `whispertrad.py` (redirect, excepthooks, tray menu, pause, quit, request-queue protocol), `settings_gui.py` (request dispatch + new `LogViewerWindow`), `packaging/WhisperTrad.spec` (`console=False`), and the `docs/glossary.md` "Tray menu" / "App console" entries already updated during design. No new module for the viewer window — it lives beside the settings GUI that owns the Qt thread.
- **stdout/stderr redirect**: at `main()` start, `sys.stdout` and `sys.stderr` are replaced with append-mode handles on the same file as `app.log`, unconditionally (dev + frozen). Replaces the current `console=True`/`print()`-to-console behaviour. Everything `print()`s into the void no more — it goes to the log. Seam: a `redirect_stdio(log_path)` helper returning the new file objects, so tests can point it at a temp path.
- **warmup/startup → log()**: `_warmup_models()` and the `main()` banner prints become `log()` calls (the existing `log()` appends timestamped lines to `app.log`). The `print("Preloading model...")` / `print("Model ready...")` progress moves to `log()`.
- **excepthook**: install `sys.excepthook` **and** `threading.excepthook`, each writing a formatted traceback to `app.log` via `log()`. Seam: `install_excepthooks(log_fn)` — injectable sink, testable by raising/formatting a real exception.
- **Tray menu** (`whispertrad.py:_start_tray`): menu = 設定 (existing `open_settings_gui`) / 暫停錄音 (toggle) / 開啟 Debug Log (`open_log_viewer`) / 退出 (`_quit`). Pause is a module-level `_paused` flag consulted in `hook_proc` before the gesture fires; label flips 暫停錄音/恢復錄音 on toggle. Seam: the hook_proc guard extracted as a small pure function `hotkey_allowed(paused, ...)`.
- **退出**: tray thread posts `PostThreadMessageW(main_thread_id, WM_QUIT, 0, 0)`; `main()` records its thread id at startup. `GetMessageW` returns 0 → loop exits → `UnhookWindowsHookEx` runs → process ends (daemon threads die with it). Tray icon is also stopped.
- **Request-queue protocol** (`whispertrad.py` → `settings_gui.serve`): extend `_settings_gui_reqs` payloads from `(cfg_path, on_close)` to tagged tuples `("settings", cfg_path, on_close)` / `("log", log_path, None)`. `settings_gui._drain_reqs` dispatches on the tag, opening `SettingsWindow` or `LogViewerWindow`. Existing single-window guard pattern (`_settings_win`) is mirrored for the log viewer.
- **LogViewerWindow**: a `QPlainTextEdit` (read-only) + Copy button, constructed on the settings-GUI thread. On open: reads the whole `app.log` into the widget. Tail: a ~500 ms `QTimer` polls the file for appended bytes and appends them; auto-scrolls to bottom unless the user has scrolled up. Missing-file/new-file handled by reopening on poll. PySide6-optional: if the GUI thread can't boot, the tray action logs a failure instead of crashing.
- **Packaging**: `packaging/WhisperTrad.spec` EXE `console=False`. Diagnostics continue to `app.log` next to the exe (existing two-root `paths` seam unchanged).
- **app.log growth**: no rotation this round — the file grows unbounded (existing behaviour).

## Testing Decisions

- **Good test**: pure, dependency-free seams only — never the Win32 hook, the pystray menu rendering, `PostThreadMessageW`, or real Qt rendering.
- **`redirect_stdio`** — with a temp path, calling it returns two file objects that append to that file; a subsequent write lands in the file. Prior art: temp-dir pattern in `test_paths.py`.
- **`install_excepthooks`** — inject a temp-log sink, invoke the installed main/threading hooks with a fabricated exception, assert the formatted traceback reaches the sink.
- **`hotkey_allowed` guard** — pure function test: paused → hotkey does not fire; unpaused → fires. Prior art: `test_gestures.py` (pure state-machine tests), the existing `test_whispertrad.py` (imports the real module).
- **`log()` still appends timestamped lines** — existing behaviour, extend `test_whispertrad.py` if not already covered.
- **Request dispatch** — the settings-GUI `_drain_reqs` tag branching is covered offscreen like `test_settings_gui.py` (module-level `QApplication`, `QT_QPA_PLATFORM=offscreen`), asserting the "log" tag opens a viewer window and the "settings" tag still opens `SettingsWindow`.
- **Not unit-tested**: pystray menu wiring, the `WM_QUIT` post, `AllocConsole`-free behaviour (gone), the visual `LogViewerWindow` rendering, `console=False` packaging — manual verification, matching prior packaging specs.

## Out of Scope

- Deleting the `docs/glossary.md` "App console" terminology is already done; no further doc churn.
- Log rotation / size capping of `app.log`.
- Search/filter/colour the log viewer content (copy + follow-tail only).
- Opening `app.log` in an external editor as an alternative to the viewer.
- Any change to `start-whispertrad.bat` beyond what stdout/stderr redirect implies (dev still runs `python.exe`; the redirected process simply has nowhere to print).
- 暫停錄音 semantics beyond the hotkey guard (no bubble/pause-state UI).

## Further Notes

- Supersedes the glossary's original "開啟 Console via `AllocConsole`" design: the choice of a Qt log viewer (over a live allocated console) was made in grilling because a live console cannot show logs written *before* it was opened; the viewer replays the full `app.log` history. The glossary was updated to match.
- The log viewer shares the settings-GUI daemon thread; opening it does boot that thread (same cost as opening Settings today). Accepted trade-off in grilling.
- `_warmup_models` is called synchronously in `main()` before the tray exists; its messages now land in `app.log` via `log()`, and the bubble "WhisperTrad ready · <backend>" notification (already `log()`ed in `notify()`) remains the user-facing startup signal.
