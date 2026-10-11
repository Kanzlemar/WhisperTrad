# Spec — Consolidate Text Shaping Behind One Seam

Status: in-progress

## Problem Statement

Currently, text post-processing is scattered across three modules:
1. `converter.py`: A shallow 29-line wrapper around OpenCC `s2hk` and `POST_FIX` table.
2. `settings.py`: Owns the policy predicate `should_convert(cfg, language)`.
3. `session.py`: `Session` acts as a procedural coordinator between `should_convert` and `converter.convert()`, requiring callers to inject both `converter` and `should_convert` as separate parameters.

This creates architectural friction:
- Locality is split: deciding *whether* to convert is in `settings.py`, while *how* to convert is in `converter.py`.
- `Session` has a bloated interface and leaks text transformation orchestration details.
- Deletion test: deleting `converter.py` only moves 30 lines, but deleting the concept leaves `Session` tangled with conversion rules.

## Proposed Architecture

Deepen `converter.py` into a deep text shaping module (`TextShaper` / `converter.shape`):
- **Interface**:
  - `shape(text, language="", cfg=None)`: Main entry point. Inspects configuration and language gating; returns shaped text (Hong Kong Traditional + colloquial phrase fixes) if applicable, or original text if bypassed.
  - `convert(text)`: Unconditional OpenCC `s2hk` + `POST_FIX` transformation (backward-compatible).
  - `should_convert(cfg, language)`: Policy predicate encapsulated in `converter.py` (re-exported by `settings.py` for compatibility).
  - `TextShaper`: Class encapsulating the OpenCC instance and transformation pipeline, allowing test injection.
- **Session Seam**:
  - `Session` accepts `converter` (or `shaper`), and calls `converter.shape(text, language, cfg)` in a single clean step without orchestrating `should_convert`.
  - For backward compatibility with tests injecting custom `should_convert`, `Session` falls back to the injected predicate if `shape` is not supported.
- **Settings**:
  - `settings.py` delegates `should_convert` to `converter.should_convert` (or re-exports it), keeping `settings.py` focused strictly on config validation and persistence.

## Tickets

- `01-deepen-converter.md`: Implement `TextShaper`, `shape()`, and `should_convert()` in `converter.py`.
- `02-rewire-session-and-settings.md`: Update `session.py`, `settings.py`, and `whispertrad.py` to use `converter.shape()`.
- `03-expand-tests.md`: Add comprehensive tests for text shaping and update existing test suites.
