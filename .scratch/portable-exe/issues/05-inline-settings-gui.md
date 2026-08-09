# 05 ??Settings GUI inline in-process

**What to build:** Opening Settings no longer spawns `python settings_gui.py`. The PySide6 window launches on a dedicated QApplication thread inside the main process, while the Win32 keyboard-hook message loop keeps running.

**Blocked by:** None ??can start.

**Status:** done (impl on branch Portable; runtime verified by launching the built exe)

- [ ] No `Popen([sys.executable, settings_gui.py, ...])` in the codebase
- [ ] The PySide6 GUI runs concurrently with the hotkey loop (dictation continues while settings open)
- [ ] Bootup/main process does not import PySide6 until the GUI is actually opened (keep main hotkey path light)
- [ ] Frozen build resolves the GUI module without an external python.exe