# Spec — 已安裝模型 registry: single owner (model registry owner)

Status: ready-for-agent

## Problem Statement

The 已安裝模型 registry — the central concept of the model manager (ADR-0004) —
has no single owner. Its shape validation and read interface live in the
settings module, its lifecycle mutations (adopt / install / uninstall) live in
the model manager module, and the model manager re-exports three pure
pass-through relays of the settings module's reads so the settings GUI can
import either module. Understanding the registry means bouncing between three
files; the relays hide nothing (the deletion test fails them), and membership
logic is re-implemented (`is_installed`) next to a read that already provides
it.

## Solution

Collapse the registry's read interface into one module — the settings module,
which already owns the config shape, validation and the preset resolution that
consults the registry — and delete the pass-through relays. The model manager
keeps what it genuinely owns: lifecycle mutation and the catalog/search surface.
One interface for the concept; the GUI and preset resolution go through it.

## User Stories

1. As a developer, I want all registry reads (installed list, entry lookup,
   lookup-by-source-dir, is-installed) behind one interface, so that I learn
   the registry once and there is one place to fix a registry bug.
2. As a developer, I want to delete the three pass-through relays, so that
   navigating "who reads the registry" doesn't require bouncing between two
   modules.
3. As a developer, I want `is_installed` to be expressed through the existing
   registry read, so that membership logic isn't implemented twice.
4. As a developer, I want the model manager's docstring to state that the
   registry's shape is owned by the settings module, so that the ownership
   split is navigable, not implied.
5. As a user, I want the 模型管理 page and the 模型 page to keep behaving
   exactly as today, so that this refactor changes no behaviour.
6. As a developer, I want the GUI tests to exercise the registry reads through
   the single interface, so that the consolidation is pinned by tests.

## Implementation Decisions

- **Settings module owns the registry's read interface**: the validated
  installed list, entry lookup, by-source lookup, and the installed-options
  assembly (already there) remain the single read surface. A new
  is-installed predicate lives beside them, expressed via the existing lookup.
- **Model manager drops the relays** (`installed`, `installed_entry`,
  `installed_for_source`, `is_installed`): its consumers — the settings GUI —
  call the settings module directly, as they already do for preset options.
  `resolve_dir` and the catalog/search/lifecycle functions stay in the model
  manager unchanged.
- **Ownership statement**: each module's docstring names the split — settings
  module: registry shape + reads + preset resolution; model manager: lifecycle
  + catalog + search. This is the fix for the "no single owner" friction, not a
  move of the lifecycle half (the mutation half earns its keep and stays put).
- No schema change; no interface change to the settings GUI or the
  `HubBackend`/install path.

## Testing Decisions

- What makes a good test: assert registry reads through the single interface
  with a temp settings file — external behaviour, no GUI, no model downloads.
- Modules under test: the settings module's registry reads (already partially
  covered by `test_settings.py` — extend for the new is-installed predicate and
  the by-source lookup), and the settings GUI's model pages, which now resolve
  through one module instead of two.
- Prior art: `test_settings.py` (stdlib unittest, tempdir + injected file path)
  and `test_model_manager.py` (fake hub backend + catalog fixtures).

## Out of Scope

- Moving the lifecycle half (adopt/install/uninstall) into the settings module.
- The `backend_label` duplication (separate spec), though both land in the
  settings module's display surface.
- Any change to ADR-0004's decisions: the registry in settings.json stays the
  source of truth; bundled models are adopted, never copied.

## Further Notes

- Identified in the 2026-08-15 architecture review (candidate 3): three relays
  in the model manager failed the deletion test — deleting them merely moves
  `settings` imports into the GUI, so they concentrate nothing.
- ADR-0004 decided the feature, not the read-interface location; this spec
  resolves the ownership ambiguity it left open.
