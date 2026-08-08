# 02 — Audio I/O module

**What to build:** one module owning the seam with the recording hardware — a device catalogue, a pure name-resolution rule with a deterministic WASAPI preference, and a single recorder implementation. The settings GUI's device dropdown reads the same catalogue the recorder's resolution uses.

**Blocked by:** None — can start immediately.

**Status:** ready-for-agent

- [ ] Device catalogue and resolution are pure functions, unit-tested with a fake host-API list; ambiguous names deterministically prefer the WASAPI variant.
- [ ] The settings GUI's device dropdown is populated from the same module.
- [ ] A single recorder implementation exists; no second copy of the sounddevice wrapper anywhere.
- [ ] The resolution rule is tested for unique names, ambiguous names, explicit indices, and uneditable values falling back to the default.
