## Agent skills

### Issue tracker

Issues and specs live as markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Domain docs

Single-context: `docs/glossary.md` plus ADRs in `docs/adr/`. See `docs/agents/domain.md`.

### Checks & tests

- Tests: `.venv\Scripts\python.exe -m unittest discover -p "test_*.py"` (do not use system `python -m pytest`).
- Guardrails: `.venv\Scripts\python.exe tools/check.py` (`--fast` runs static checks only, wired to `.git/hooks/pre-commit`).

### Process

Commit small and often: one logical change per commit, and never leave
multi-file working-tree drift uncommitted overnight. (War story: three entry
files were silently reverted at one second past 2:38am and sat uncommitted;
only mtime forensics caught it. Small, frequent commits turn such a clobber
into a visible diff within minutes.)
