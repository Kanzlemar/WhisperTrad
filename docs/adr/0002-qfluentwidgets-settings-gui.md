# ADR-0002 — 採用 PyQt-Fluent-Widgets 重造設定視窗

- Status: Accepted
- Date: 2026-08-10

## Context

設定視窗(`settings_gui.py`)而家係一行 PySide6 `QFormLayout` 嘅極簡 form,視覺上同現今 Windows 11 格格不入,亦毫無主題支援。用戶要求:「modern 啲」== Windows 11 Fluent 風格 + 系統 light/dark 主題 + 可自選 accent colour。起層要喺 PySide6 上嘅 Fluent 視覺、acrylic/mica 半透明、sidebar navigation、主題引擎由零手寫係大工程且難追 Win11 原生質感。

## Decision

設定視窗改用 **`PyQt-Fluent-Widgets`(`qfluentwidgets`,PySide6 綁定)**:一個開源嘅 Win11 Fluent Design 元件庫,內置 sidebar navigation、acrylic/mica、light/dark 主題系統(可跟系統 AUTO)、accent colour swatches、全套 Fluent 控件,並有官方 PyInstaller 打包支援。

- Sidebar 六頁:**一般 / 錄音 / 熱鍵 / 語言 / 模型 / 外觀**。
- 主題 + accent 存返 `settings.json` 新 `ui` section(ADR-0001 後 repo 以 settings.json 為唯一 config source 嘅慣例),預設:theme=跟系統,accent=#22D2FF(沿用 bubble 嘅品牌色)。
- 開機自啟動用 HKCU Run key 實作,放「一般」頁;main app 驗證依 status 反映 checkbox 初始狀態。

## Consequences

- 新 dependency `PyQt-Fluent-Widgets` 入 bundle;packaging spec 要加集佢嘅 data/translations(qfluentwidgets 有官方 PyInstaller 指引)。
- 開發機要 `pip install PyQt-Fluent-Widgets` 先行得起 settings GUI;`_HAS_PYSIDE` fallback 路徑照舊保得住非 GUI 環境。
- 主題/accent 由 qfluentwidgets 全局路徑設定(setTheme / setThemeColor),用家改完即時生效(視窗內),下次開窗讀返。
- 放棄手寫 QSS;視覺一致性好過自己砌,但風格跟足 qfluentwidgets 預設(可接受)。

## Amendment 2026-12-18 — Variant B control centre

設定視窗已重做為四個 pill tab 嘅控制中心(Variant B;見
`.scratch/settings-gui-redesign/spec.md`)。qfluentwidgets 仍然係 widget
library,但 shell 同 tile 嘅顏色而家由一個 palette/token QSS 層統一提供
(`settings_gui.py` 嘅 `_palette`、`_tile_stylesheet`、`_model_control_qss`、
`_model_button_qss` 同 `_apply_shell_style`)。呢個 amendment 只取代上面
「放棄手寫 QSS」嗰句喺 `settings_gui.py` 嘅適用範圍;其餘 ADR-0002 決定不變。
