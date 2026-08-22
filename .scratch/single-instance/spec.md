# Spec — 單一 instance 保護（duplicate launch 轉做通知，唔再殺 process）

Status: ready-for-agent

## Problem Statement

The launcher kills every running WhisperTrad before starting a new one. A
double-double-click (habit, or believing the first click failed) therefore
murders the in-flight instance — historically mid-model-warmup, which is
exactly why the app "needed several tries to open". The kill step also adds a
slow process scan to every start, and two instances racing the same
settings.json remains possible on paths the launcher doesn't cover (e.g. the
portable exe started twice).

## Solution

The app itself owns single-instance-ness. First launch acquires a named mutex;
any later launch detects the live instance, pings it, and exits silently. The
live instance answers the ping with a visible bubble ("已經喺度行緊"). The
launcher drops its kill step entirely — 退出 via the tray stays the only way
to stop the app, and a crashed process leaves no stale lock behind because a
mutex dies with its owner.

## User Stories

1. As a user, I want double-clicking the launcher twice to leave exactly one
   running app, so that I never kill a starting instance by impatience.
2. As a user, I want the already-running instance to show a short bubble when
   I try to start it again, so that I get feedback instead of silence.
3. As a user, I want the second launch to exit instantly without flashing any
   window, so that retrying never makes things worse.
4. As a user, I want a crashed previous run to leave no lock behind, so that a
   restart always works without me hunting zombie processes.
5. As a user, I want the launcher to start the app fast, so that I don't wait
   for a process scan before anything happens.
6. As a developer, I want the duplicate-detection logic behind an injectable
   seam, so that I can test contention without spawning real desktop
   processes.
7. As a developer, I want the second process to bail out before it builds the
   transcriber or opens the settings store, so that a duplicate never touches
   the model pool or settings file.

## Implementation Decisions

- **A new instance-seam module** owns three operations: acquire (named mutex,
  abandoned automatically when the owning process dies), signal-alive (named
  event), and register a callback invoked when the event is signalled. Mutex
  and event names are injectable so tests use unique names per run.
- **Global namespace names** so even two Windows sessions can't run two apps
  against one settings.json; the LL keyboard hook is per-session but shared
  state (settings, models) is not.
- **Duplicate exit is early**: the acquire check happens at the very top of
  the app entry point, before the config store starts and before any
  transcriber/warmup work; on duplication the process signals and exits 0.
- **The live instance answers with a bubble only** — it must not auto-open
  the settings window (focus stealing); opening settings stays a tray-menu
  action. The ping listener runs on a daemon thread.
- **The launcher loses its kill step**: it checks Python presence and starts
  the app windowed, nothing else. No `--force`/`--replace` flag in scope.

## Testing Decisions

- Good tests assert external behaviour: acquiring twice fails and fires the
  first owner's callback; the app entry point exits early (no transcriber
  constructed) when the mutex is already held; a free environment acquires
  cleanly. Unique injected names per test run keep cases independent.
- Modules under test: the new instance seam; the app entry point's early-exit
  branch (same patched-main harness as the startup-order regression test).
- Prior art: the startup-order test's mock-the-module harness; fake-resource
  style of the autostart registry tests.

## Out of Scope

- Cross-machine single-instancing, update-style "hand over to new version"
  flows, any CLI force/replace flag, and rewriting the launcher beyond
  removing the kill step.

## Further Notes

The tray 退出 menu item remains the supported shutdown path; with the kill
step gone it becomes load-bearing, so the duplicate-launch bubble should stay
visible long enough to read.
