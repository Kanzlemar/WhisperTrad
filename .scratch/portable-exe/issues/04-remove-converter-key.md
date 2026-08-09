# 04 ??Remove `converter` settings key

**What to build:** The `converter` key disappears from the settings schema and the shipped `settings.json`; nothing reads it at runtime. The Settings GUI shows no converter group, and the settings tests cover the new schema.

**Blocked by:** 03 ??Inline converter (drop subprocess)

**Status:** done (impl on branch Portable)

- [ ] `settings.py` defaults no longer include a `converter` key
- [ ] `settings.json` no longer carries the key
- [ ] `settings_gui.py` no exposes a converter editor
- [ ] `test_settings.py` asserts the key is gone + a `device=default` default stays