# Spec — Build 指紋：exe 講得出自己邊個 commit build

Status: ready-for-agent

## Problem Statement

The portable build records nothing about its provenance. A bug report from the
exe can't be matched to a commit — this session's diagnosis had to fall back
to file mtimes and guesswork to work out which era of code was running.

## Solution

The build stamps the bundle with a fingerprint (short commit hash, UTC build
time, builder Python version) as a small JSON file next to the executable. At
startup the app logs it in the banner: `build <hash> @ <date>`. Dev runs,
having no stamp, log that they're dev. Reading the stamp is best-effort and
can never block or break startup.

## User Stories

1. As a user reporting a bug, I want my app.log's first lines to identify the
   exact build, so that helpers know what I'm running.
2. As a developer, I want to confirm a rebuild actually landed by reading one
   log line, so that I never test a stale exe again.
3. As a developer, I want dev runs labelled as dev, so that exe-only reports
   are distinguishable at a glance.
4. As a developer, I want the stamp written by the build script, so that it
   can never drift from reality by hand-editing.
5. As a developer, I want a missing/corrupt stamp handled quietly, so that
   odd environments still boot.

## Implementation Decisions

- **Written by the packaging script** after the bundle is laid down: short
  commit hash (from git in the repo), UTC timestamp, Python version — JSON at
  the writable user root beside the exe, not inside the immutable bundle
  internals.
- **Read at startup, logged once** in the existing banner; absent file →
  "dev run" wording; unreadable content treated like absent (never raises).
- **No versioning scheme** (no semver, no release numbering) — provenance
  only.

## Testing Decisions

- Good tests assert external behaviour: with a temp stamp present the banner
  line contains hash and date; without one it says dev; corrupt JSON behaves
  as absent. The writer is tested with an injected git-command fake rather
  than requiring a real repo state.
- Prior art: LoggingSeamsTest for banner/log assertions; injected-fake style
  used across the suite.

## Out of Scope

- Embedding the stamp into the exe binary itself, update/version negotiation,
  and any release tooling beyond the single stamp write.

## Further Notes

Pairs naturally with the truthful-startup-status work — both extend the same
banner — but ships independently.
