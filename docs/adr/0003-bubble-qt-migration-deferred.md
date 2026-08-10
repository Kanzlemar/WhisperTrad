# ADR-0003 — Bubble 遷移 Qt 延後為獨立工作項

- Status: Accepted (decision recorded; work deferred)
- Date: 2026-08-10

## Context

浮動狀態 bubble(`Bubble`, `whispertrad.py`)而家係純 Win32 GDI 手繪(自寫 SDF rasterizer、DrawTextW、UpdateLayeredWindow),零 blur/mica、字體渲染受限、互動(拖動/點擊)要自己寫。用戶想 GUI「modern 啲」,而 PySide6 已經喺 bundle 度(ADR-0002 仲會引進 qfluentwidgets),所以理論上 bubble 可以成個搬去 Qt。但呢期 scope 聚焦設定視窗 + tray/spec 配套,唔想一次過拖兩大件。

## Decision

Bubble 遷移去 Qt 唔喺今期做,另開一張獨立 ticket。決定本身先記錄落嚟,免第日有人質疑「點解仲係 Win32 GDI」。

- 遷移時機:設定視窗 + tray/spec 完成之後。
- 目標:Bubble class 由 Win32 GDI 改為 Qt(QWidget/QML),跨 thread 同 Win32 hotkey loop 溝通(命令 queue 或 `QMetaObject.invokeMethod` 方式,實際遷移時定)。
- 今期唔郁 Bubble 嘅渲染、唔郁佢嘅 6 種 state colour,亦唔加拖動/點擊。

## Consequences

- 今期 bubble 保持 Win32 GDI 不變;accent colour 要等遷移咗先可以讀 `ui.accent`。
- 「modern」呢期主要體現喺設定視窗;bubble 個外觀維持現狀,兩個 surface 唔會完美同調,屬已知取捨。
- 遷移時有埋 PySide6 + qfluentwidgets 基礎喺度,成本比而家喺 GDI 度進化低。