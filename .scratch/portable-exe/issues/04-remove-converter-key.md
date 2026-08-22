# 04 ??Remove `converter` settings key

**What to build:** The `converter` key disappears from the settings schema and the shipped `settings.json`; nothing reads it at runtime. The Settings GUI shows no converter group, and the settings tests cover the new schema.

**Blocked by:** 03 ??Inline converter (drop subprocess)

**Status:** resolved (verified on main)

## Answer

Implemented; merged into `main`. `settings.py` drops a legacy `converter` key on load (no runtime reader), the shipped/packaged `settings.json` carries none (`packaging/build.py` writes the root `settings.json` without it), and `settings_gui.py` has no converter editor. `test_settings.py` asserts the legacy key is dropped and `recording.device=default` is shipped.

- [x] `settings.py` defaults no longer include a `converter` key
- [x] `settings.json` no longer carries the key
- [x] `settings_gui.py` no exposes a converter editor
- [x] `test_settings.py` asserts the key is gone + a `device=default` default stays