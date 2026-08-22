# 01 — 誠實啟動狀態：settings 路徑 + 載入中/模型就緒通知

**What to build:** startup that doesn't lie. The banner logs the absolute
path of the live settings.json (dev and frozen each show their own). The
opening bubble reads "載入模型中…" instead of claiming ready; when preload
finishes, a "模型就緒 · <backend> · <秒數>" notification fires through the
notify seam; a failed preload shows its own notice while keeping the existing
on-demand fallback.

**Blocked by:** None — can start immediately.

**Status:** resolved

- [x] Banner log contains the resolved settings file path; dev run and
      injected-root run each log their own path
- [x] Opening bubble text is a loading state (no "ready" claim)
- [x] Warmup completion emits exactly one ready notice including duration;
      failure emits the failure notice and still logs the traceback
- [x] Startup-order regression test stays green (tray before warmup, pump
      never blocked)

## Comments

- Banner line `settings: <abs path>` logged right after the store opens —
  dev root and frozen user-root self-identify by path.
- Opening bubble now `載入模型中… · <backend>`; the ready claim moved to where
  it's true: `_warmup_models` notifies `模型就緒 · <backend> · <n.n秒>` exactly
  once on success, `模型預載失敗 · 首次聽寫會即場載入` on failure (traceback still
  logged).
- Tests: `TruthfulStartupStatusTest` (ready notice count/shape, failure
  notice + traceback, banner path under injected root, loading-not-ready
  opening bubble); StartupOrderTest untouched and green.
