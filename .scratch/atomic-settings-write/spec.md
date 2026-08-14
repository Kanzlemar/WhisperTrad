# Spec — Atomic settings write (settings write race)

Status: ready-for-agent

## Problem Statement

The settings GUI thread saves settings.json by truncating and rewriting the file
in place, while the hotkey hook cold-reads the same file on every keydown. A
keystroke that lands inside the write window reads a partially-written file; the
settings module's load falls back to defaults, so that keystroke runs with the
default hotkey, default preset and default language. With a non-default hotkey
configured, dictation can be swallowed by the wrong rule or started under the
wrong model, with no error reported anywhere.

## Solution

`save_settings` writes to a temp file in the same directory and atomically
replaces the target. Readers always see either the complete old file or the
complete new file — never a partial one. The cold-read convention (no shared
in-memory state) stays exactly as designed; only the write side becomes safe.

## User Stories

1. As a user, I want saving settings from the GUI to never corrupt what the
   hotkey sees, so that dictation never transiently runs with default settings.
2. As a user, I want saving settings while talking to still transcribe with my
   configured model, language and hotkey, so that changing options never breaks
   an in-flight dictation.
3. As a developer, I want `save_settings` and `load_settings` to keep their
   current interfaces, so that no caller or test needs to change.
4. As a developer, I want a crash between write and rename to leave the old
   settings.json intact, so that a failed save can't blank my configuration.
5. As a developer, I want concurrent load-during-save to be testable, so that
   this race is pinned and can't regress.

## Implementation Decisions

- **Atomic replace inside the settings module's `save_settings`**: write to a
  temporary file in the same directory (same filesystem, so `os.replace` is
  atomic on Windows), flush and fsync before replacing, then `os.replace` onto
  the target path. Clean up the temp file on failure.
- **No lock**: the atomic-replace property makes the cold read safe without a
  lock; a lock would add a new invariant for no benefit at this read/write ratio.
- **Load behaviour unchanged**: the existing fallback-to-defaults path in
  `load_settings` remains as the last-resort for a genuinely corrupt or absent
  file — it just should no longer fire on ordinary saves.
- The per-keydown `load_settings` call (full deep-merge + validation) is out of
  scope here; it is a performance property, not a correctness one (see Further
  Notes).

## Testing Decisions

- What makes a good test: assert the file-level contract — a writer in a loop
  while a reader loop loads must never observe an exception from a partial JSON,
  and must always see either the old or the new complete configuration.
- Modules under test: the settings module's `save_settings`/`load_settings`
  pair (concurrent writer/reader over a temp file, including a crash-after-write
  simulation that asserts the old file survives), plus the existing sequential
  suites staying green.
- Prior art: `test_settings.py` (stdlib unittest, tempdir + injected file path).
  The concurrency test uses the same injected-path style with threads.

## Out of Scope

- Caching the parsed settings to avoid per-keystroke parsing (performance, not
  correctness; the review flagged it as the same principle at unbounded rate,
  but it is a separate optimisation).
- A config watcher / push model; the cold-read convention is intentional.
- Any change to the settings GUI's save flow beyond what `save_settings` does.

## Further Notes

- Identified in the 2026-08-15 architecture review (candidate 2): the app's
  only state channel is shared by the GUI thread (write) and the hook thread
  (read per keydown); the fix concentrates in one function.
- This is the top recommendation of that review: it is the cheapest
  load-bearing change and it makes the hotkey decision module (separate spec)
  safe to deepen afterwards.
