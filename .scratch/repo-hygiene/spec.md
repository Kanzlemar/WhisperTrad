# Spec — Repo 衛生：runtime 產物歸位、.gitignore 落地、ticket 狀態講真話

Status: ready-for-agent

## Problem Statement

The repo root carries untracked runtime artifacts nobody has claimed (several
`.ckpt` files, a hyperparams yaml, a voice-profile backup, a delivery
history), so `git status` is permanently noisy and it's unclear what a fresh
clone would miss. An uncommitted .gitignore change floats in the working
tree. Several `.scratch` issues marked Implemented in prose still show
unticked acceptance boxes — the tracker's state lies to the next agent. And
the working tree once had tracked files silently reverted overnight; only
mtime forensics caught it, which small, frequent commits would have made
obvious.

## Solution

Triage every root artifact to a deliberate home (ignored pattern with the
writer documented, or relocated), land the pending .gitignore change as its
own commit, sweep `.scratch` checkbox/status state to match reality, and
write down the small-commits convention so the next silent clobber is visible
in minutes.

## User Stories

1. As a developer, I want `git status` clean after a fresh clone plus a normal
   app run, so that real changes stand out.
2. As a developer, I want each ignored artifact's writer recorded next to its
   ignore rule, so that future me knows what regenerates it.
3. As a developer, I want nothing deleted before its writer is identified,
   so that triage can't destroy data some feature still reads.
4. As an agent, I want `.scratch` acceptance boxes to reflect reality, so that
   I don't re-implement done work or skip open work.
5. As a developer, I want the small-commits convention written down, so that
   a working-tree clobber like the overnight revert incident is catchable via
   history within minutes.

## Implementation Decisions

- **Research first**: identify the writers of the checkpoint/yaml/backup/
  history artifacts in the repo root (suspected: the voice-profile pipeline
  and the delivery-history logger) before touching anything; document each
  finding beside its decision.
- **Ignore, don't move**: runtime artifacts get .gitignore patterns; no code
  path changes location in this effort.
- **The pending .gitignore diff** is reviewed, then committed alone.
- **Scratch sweep**: for each resolved issue under `.scratch`, unticked boxes
  are either ticked (work verified done) or annotated why they don't apply;
  Status lines consistent throughout.
- **AGENTS.md gains one process line**: commit small and often; never leave
  multi-file working-tree drift uncommitted overnight.

## Testing Decisions

- Process feature — no unit tests. Acceptance is mechanical: `git status`
  clean after clone + run; grep-verified consistency of resolved tickets'
  checkboxes and Status lines; the convention line present.

## Out of Scope

- Changing where the app writes its runtime artifacts, archiving/deleting old
  `.scratch` features, and any CI enforcement of these conventions.

## Further Notes

The overnight-revert incident (three entry files reverted at one second past
2:38am, uncommitted) is the motivating war story — record it in the sweep
commit message so the lesson ships with the fix.
