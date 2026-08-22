## Agent skills

### Issue tracker

Issues and specs live as markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Domain docs

Single-context: one `CONTEXT.md` at the root plus ADRs in `docs/adr/`. See `docs/agents/domain.md`.

### Process

Commit small and often: one logical change per commit, and never leave
multi-file working-tree drift uncommitted overnight. (War story: three entry
files were silently reverted at one second past 2:38am and sat uncommitted;
only mtime forensics caught it. Small, frequent commits turn such a clobber
into a visible diff within minutes.)
