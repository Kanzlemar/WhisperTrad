# 05 ??Settings GUI inline in-process

**What to build:** Opening Settings no longer spawns `python settings_gui.py`. The PySide6 window launches on a dedicated QApplication thread inside the main process, while the Win32 keyboard-hook message loop keeps running.

**Blocked by:** None ??can start.

**Status:** resolved (verified on main)

## Answer

Implemented; merged into `main`. `whispertrad.open_settings_gui()` runs the PySide6 window on a daemon thread that imports `settings_gui` lazily (bootup stays PySide6-free), while the Win32 keyboard-hook message loop keeps running — dictation continues with Settings open. No `Popen(python settings_gui.py)` remains.

- [x] No `Popen([sys.executable, settings_gui.py, ...])` in the codebase
- [x] The PySide6 GUI runs concurrently with the hotkey loop (dictation continues while settings open)
- [x] Bootup/main process does not import PySide6 until the GUI is actually opened (keep main hotkey path light)
- [x] Frozen build resolves the GUI module without an external python.exe