# Spec — Warmup 誠實狀態：settings 路徑 log + 「模型就緒」通知

Status: ready-for-agent

## Problem Statement

Since warmup moved off the startup thread, the first bubble claims "ready ·
<backend>" while the model is still loading — the UI lies for up to ~40s, and
a dictation landing mid-load silently queues on the model pool. Separately,
dev runs and the portable build each own a settings.json (repo root vs next to
the exe) and nothing in the log says which one is live; diagnosing "my setting
didn't apply" took file-mtime forensics.

## Solution

Startup tells the truth end-to-end. The banner logs the exact settings file in
use (which also self-identifies dev vs frozen by its path). The opening bubble
says loading, and warmup completion raises a visible "模型就緒" notification
with how long it took; a failed preload notifies too instead of only logging,
since the user-visible consequence (slower first dictation) is real.

## User Stories

1. As a user, I want the log's first lines to name the settings.json actually
   in use, so that I can verify I'm editing the right file.
2. As a user, I want the opening bubble not to claim ready before the model
   is loaded, so that I trust the status.
3. As a user, I want a positive "模型就緒" notification when preload finishes,
   so that I know the first dictation will be fast.
4. As a user, I want that notification to include the load duration, so that I
   can tell whether slow starts are normal for my model.
5. As a user, I want a visible notice when preload fails, so that a slower
   first dictation doesn't look like a hang.
6. As a developer, I want these notifications on the existing notify/log
   seams, so that no new plumbing is introduced.

## Implementation Decisions

- **Settings-path line in the banner**: one log line with the absolute path
  resolved through the paths module (dev root vs frozen user-root falls out
  naturally). Log-only; no GUI surface.
- **Opening bubble reworded** to a loading state naming the backend label;
  it must remain non-blocking and short-lived like today's.
- **Warmup completion notification** flows through the existing notify seam
  (bubble + tray balloon plumbing), text includes backend label and elapsed
  seconds; **failure notification** keeps the existing on-demand fallback
  behaviour and adds the visible notice alongside the existing traceback log.
- No new seams: notify(), log() and the warmup function are the whole surface.

## Testing Decisions

- Good tests assert external behaviour via a notify recorder and log content:
  the banner contains the resolved settings path; completion emits exactly one
  ready notice carrying the duration; failure emits the failure notice and
  still logs the traceback. Ordering stays pinned by the existing
  startup-order regression test.
- Modules under test: the app entry point/warmup wrapper with injected fakes.
- Prior art: LoggingSeamsTest (log content), StartupOrderTest (patched-main).

## Out of Scope

- Progress percentage during load, queue/ETA feedback for a dictation waiting
  on the pool lock, tray tooltip state machine, and any change to warmup
  itself.

## Further Notes

The ready notification doubles as the "safe to dictate" signal users lost when
warmup went async — keep its wording distinct from the opening bubble.
