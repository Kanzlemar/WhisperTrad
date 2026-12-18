# Spec — 設定視窗 UI 現代化（第二輪）：控制中心（Variant B）

Status: done — implemented on `feat/settings-gui-control-centre` (2026-12-18; tickets 01–06 resolved, code review findings fixed). Not yet merged to `main`.

## Problem Statement

第一輪現代化（`667b0ad`，`.scratch/settings-gui-modern/spec.md`）只係換咗
PyQt-Fluent-Widgets 嘅 `FluentWindow` 外殼，頁面內容仍然係第一代留低嘅
手砌 `QGridLayout` form。結果係「殼係 Fluent、入面係老土 form」，而且排版
有幾個實測得出嘅硬傷（2026-12-17 開住 760×1036 嘅實際視窗量度）：

- **側欄收埋做 icon rail。** 視窗寬 760px，但 qfluentwidgets
  `NavigationPanel.minimumExpandWidth` 預設 1008 → 側欄得 48px，七個 nav
  item 得返七個冇字嘅 icon，用戶根本唔知邊個係「錄音」邊個係「模型」。
- **設定 label 隱形。** `_Page.add_row` 用咗 raw `QtWidgets.QLabel`，唔係
  qfluentwidgets 嘅 text widget；實測 foreground palette = #ffffff、背景白
  →「開機自啟動」「錄音裝置」「聽寫熱鍵」「語言」全部欄位名睇唔到，得個
  control 同下面一行細字 hint。
- **50/50 兩欄 grid。** label 欄同 control 欄各 335px：ComboBox 由畫面中線
  開始、拉到 335px 闊；hint 由 card 最左邊 span 兩欄；card 內邊距得 9px，
  上下左右唔對稱。成個 form 好似未 align 好咁。
- **每頁一條 693×32 全闊青藍「儲存」bar。** 除模型管理外，六個 page 各自
  repeat 同一個 global save（`save()` 其實讀晒所有 page）。佢係成個視窗
  唯一嘅 primary action，大聲到壓過所有設定；又冇 disabled/dirty state，
  撳完得個 toast。
- **又高又空。** `resize(760,560)` 之後，layout sizeHint 1104px 高 → 視窗
  被迫 760×1036；內容只佔頂部一截，下面 60–80% 係空白。因為冇 scroll
  area，所以唔係「內容多要捲」，而係成個窗被撑高；「模型管理」個 list
  仲要跌落視窗底被 cut。
- **層級散。** 得一個 `SubtitleLabel` 做頁題，冇 description、冇 section
  分組；「模型」頁嘅「而家嘅模型」幾個 label 裸放喺 card 外；模型管理係
  一個大 card 入面九幾行冇 separator 嘅 row，每行三四行字，search 係 raw
  `QLineEdit`。成頁係一堵字牆。
- **顏色唔跟 theme。** mic test 嘅狀態字用死 `setStyleSheet("color:
  #7a7a7a")`、`#d43333`、`#0078d4`、`#16a34a`，light/dark 只會啱一邊。
- **中英混雜 raw token。** 開關寫 `On`、頁面寫「Mic 測試」、下拉選單直接
  出 `system`、`cuda`、`auto` 呢啲內部值。

一句講晒：問題唔係 qfluentwidgets 唔靚，係我哋只係用咗佢個外殼，內容層
完全冇用佢個 settings 元件同版面語言。人手砌嘅 grid 冇 padding、冇
hierarchy、冇 theme token，先至會有「好核突、排版好怪」嘅觀感。

## Solution

唔換 toolkit、唔加 dependency（ADR-0002 繼續有效），但**唔再跟 Windows 11
設定頁嗰套 sidebar + card row**。用家睇完三個 UI prototype 之後揀咗
**Variant B「控制中心」**：一個深色、tile-based 嘅單頁控制台。

- **冇 sidebar。** 頂部一條 top bar：左邊 `WhisperTrad` brand，跟住四個
  pill tab（**聽寫 / 錄音 / 模型 / 外觀**），active tab 係 accent 色底、深色
  字；右邊一個狀態字。
- **一頁一個大標題 + 一句 description**，下面係 2 欄 tile grid。
- **每個 setting 係一塊 tile**：上面一行細 caption（例「聽寫熱鍵」）、
  中間大字顯示而家嘅值（例 `Ctrl + Win`）、下面一句 helper、右邊或下面
  一個 accent 色 inline action（`更改 →`、`試咪 →`、`儲存變更 →`）。
  設定值就係 tile 嘅主角，唔再係 label + 控件嘅 form row。
- **window-level footer** 照留：左下 saved 狀態、右下 `還原變更` +
  `儲存變更 →`。唔再每頁一個大掣。
- 四個 tab 收納原本七頁（見下表），內容同功能一個都唔少。

### 版面規則（已由 prototype 定咗）

- **Palette（dark-first）**：canvas `#0B1220`、tile `#141D2E`、tile border
  `#2B3B53`、primary text `#F1F5F9`、caption `#7E8DA5`、accent `#22D2FF`、
  success `#6EE7B7`。數值只可以放喺一個 palette/token 模組，唔可以散落
  喺 component 度。現有 `ui.theme` 設定仍然要 work：`dark` 用上面呢套；
  `light` 用同一組 token 嘅淺色映射（canvas `#F3F4F7`、tile `#FFFFFF`、
  border `#DDE1E8`、text `#111827`、caption `#6B7280`、accent 跟
  `ui.accent`）。`system` 跟 Windows。B 嘅 tile 版面兩種 theme 都一樣，
  只係 token 值唔同。
- **Window**：預設 1000×700，最小 940×640。Top bar 約 64px 高，左右
  margin 36px；footer 約 56px 高，永遠可見。
- **Top bar**：brand 17px bold；pill tab 高約 32px、左右 padding 16px、
  radius 16px；active 用 accent 底、深色字、bold；inactive 用 caption 色、
  hover 變亮。唔用 qfluentwidgets `FluentWindow` 內置嘅
  `navigationInterface` 作為主導航（可以留返回掣或者索性用普通
  `QWidget` window 自砌 top bar；如果沿用 `FluentWindow`，要將
  navigation 隱藏／收起，唔好再出現 icon rail）。Top bar 右邊顯示
  `● 準備好` 之類狀態字；資料來源係現有 status，唔加新功能。
- **Page header**：大標題 34px bold；一句 description 12–13px caption 色，
  同一行擺右邊或者下一行；同 top bar 之間 24px。
- **Tile**：2 欄等寬 grid、gap 14px；tile padding 22px 18px；radius 16px；
  1px border；深色 tile 用 `#141D2E`。Caption 12px semibold caption 色；
  primary value 17–22px bold primary 色；helper 12px caption 色；action
  13px accent 色。Tile 高度隨內容，同一行對齊。唔用 qfluentwidgets
  `SettingCard` 嘅橫向 row 樣式。
- **Controls 入 tile**：ComboBox / SwitchButton 等現成控件照用，但要
  套用 B 嘅 palette（qfluentwidgets `setCustomStyleSheet` 或者自訂薄
  widget）；Switch 擺 tile 右邊、數值／caption 左邊。Hotkey tile 用
  keycap 樣式顯示組合（例 `Ctrl` + `Win` 兩個圓角框）。Mic tile 有一條
  accent 色音量 bars。唔用 raw `QLabel` 做 setting label（要
  `StrongBodyLabel` / `BodyLabel` / `CaptionLabel` 或者有 palette token
  嘅自訂 label），唔可以有白字白底。
- **Footer**：`SettingsWindow` level 一個 `QFrame`，放喺 stacked content
  下面，每個 tab 都見到同一個。左邊 `dirty_label`（「所有改動已儲存」／
  「有未儲存嘅改動」）；右邊 `revert_button`（`還原變更`，次要）＋
  `save_button`（`儲存變更 →`，Primary accent，未改嘢時 disabled）。
  任何 control change → `_refresh_dirty()`：同最後 stored cfg 比。
  `Ctrl+S` = save；有 dirty 時 `closeEvent` 問「儲存／唔儲存／取消」。
  成功後 `InfoBar.success("已儲存", ...)` 照舊。
- **文案**：可見文字一律廣東話；技術名（CUDA、Ctrl+V、Whisper）照英。
  `On/Off` → `開/關`；`Mic 測試` → `試咪`；`system/cuda/auto` 顯示做
  「跟隨系統／顯示卡（CUDA）／自動偵測」而 `userData` 數值不變。
- **無障礙**：每個 control 有 `setAccessibleName`；tab 順序由 top bar
  落到 tile 再到 footer；focus ring 跟 qfluentwidgets 預設；狀態唔可以
  只靠顏色（一定有文字）。
- **唔用 raw hex QSS**：所有顏色由 palette/token 嚟；刪走現有
  `_test_state` 同 model manager 嘅 hard-coded hex。

### 新資訊架構（7 頁 → 4 個 tab）

| tab | tiles | 由舊頁搬入 |
|---|---|---|
| **聽寫** | 聽寫熱鍵（keycaps）· 麥克風（裝置名＋音量 bars＋`試咪 →`）· 語言 · 簡體 → 香港繁體（switch）· 輸出方式 · 目前模型（模型名＋`CUDA · float16 · 本機`） | 熱鍵 ＋ 語言 ＋ 麥克風預覽 ＋ 模型預覽 |
| **錄音** | 錄音裝置 · 試咪（掣＋live meter＋狀態字） | 錄音 |
| **模型** | 目前模型 · 模型選擇（模型 combo、運算裝置 combo）· 模型庫（搜尋＋清單＋自訂 repo） | 模型 ＋ 模型管理 |
| **外觀** | 主題 · 強調色 · 開機自啟動 | 外觀 ＋ 一般 |

- **聽寫** 係 dashboard / 首頁：六塊 tile 跟 prototype 嗰個 2×3 排法
  （熱鍵、麥克風／語言、繁體／輸出、目前模型）。每塊 tile 顯示嘅係
  而家生效嘅值，直接可以改；「目前模型」tile 撳入去跳去「模型」tab；
  麥克風 tile 嘅 `試咪 →` 直接跑現有 `test_mic()`。
- **聽寫熱鍵**：tile 顯示 keycaps；撳 `更改 →` 進入 HotkeyCapture 狀態
  （沿用現有 capture widget 邏輯，撳新組合，顯示 `Ctrl + Win`）。
- **語言**：五個 display 值：自動偵測／廣東話／中文（簡體）／中文（繁體）／
  English；儲存值照舊 `auto`/`yue`/`zh-CN`/`zh-TW`/`en`。
- **簡體 → 香港繁體**：tile 右邊 switch，開/關有字。
- **輸出方式**：貼上 (Ctrl+V)／逐字打字；值照舊 `paste`/`type`。
- **錄音 tab**：錄音裝置 combo（`default` 顯示「預設麥克風」）；試咪
  tile 有掣、accent 色 live meter 同狀態字（錄緊／播緊／完成），狀態
  用 theme-aware 顏色，唔用 hex。行為（錄 3 秒、播返、RMS meter）不變。
- **模型 tab**：目前模型 tile（名大字＋`CUDA · float16 · 本機`）；模型
  選擇 tile（兩個 combo）；模型庫 tile 用 qfluentwidgets
  `SearchLineEdit` 搜尋＋一行一個模型 row（名、一句 description、size、
  狀態 chip、右邊安裝／取消／刪除掣），row 之間 1px separator，清單喺
  scroll area 入面；自訂 repo 安裝擺底部，唔搶眼。
- **外觀 tab**：主題三選（跟隨系統／淺色／深色）＋強調色（swatch，可重設
  返 `#22D2FF`）＋開機自啟動 switch。
- **切 tab 唔可以丟失未儲存嘅改動**：所有 tab 嘅 control 都係同一組
  in-memory state；footer 同 dirty 狀態跨 tab 一致；撳儲存先一次過寫。

## User Stories

1. As a user, I want a sidebar-free control-centre layout with top pill tabs,
   so that the settings feel like a modern app, not an admin form.
2. As a user, I want each setting shown as a tile with its current value as
   the hero, one-line help and an inline action, so that I can read my
   configuration at a glance.
3. As a user, I want the dark tile look from Variant B with accent highlights,
   so that the window feels focused and contemporary.
4. As a user, I want every tile label to be visible in both dark and light
   themes, so that I can tell what I am changing.
5. As a user, I want a normal-size window that scrolls only when needed, so
   that there is no giant blank page and no clipped model list.
6. As a user, I want one obvious save action for the whole window instead of
   a giant button on every page, so that it is clear what is saved.
7. As a user, I want the save button disabled until I change something, so
   that I know whether I have unsaved edits.
8. As a user, I want a warning when closing with unsaved changes, so that I
   do not lose work.
9. As a user, I want related settings on the same tab (hotkey and language
   together, model choice and model library together), so that I do not hunt
   across seven nearly-empty pages.
10. As a user, I want quick mic and current-model tiles on the 聽寫 dashboard
    with links to details, so that I see the important state without hunting.
11. As a user, I want the model library to be scannable and scrollable, with
    consistent rows, so that I can find and install a model.
12. As a user, I want display text in natural Cantonese rather than raw
    lowercase tokens, so that the UI does not look like a debug screen.
13. As a user, I want theme and accent choices to persist and apply to every
    tab, so that the window matches my Windows.
14. As a user, I want the mic test status to stay readable in either theme,
    so that I can tell whether it is recording or playing back.
15. As a user, I want keyboard tab order and visible focus to work, so that
    I can set everything without reaching for the mouse.
16. As a developer, I want the redesign to use only qfluentwidgets (no new
    dependency), so that packaging stays as it is.
17. As a developer, I want the existing SettingsWindow page/widget handles
    and save() behaviour kept, so that the settings and mic-test tests stay
    the seam.
18. As a developer, I want the tile/tab layout rules pinned by offscreen smoke
    tests, so that the old broken grid cannot silently come back.
19. As a user, I want unsaved edits to survive switching tabs, so that the
    footer save really saves everything I touched.

## Implementation Decisions

- **只改 `settings_gui.py` 嘅呈現層，唔改 settings schema、defaults、
  validation、save 落盤格式。** `SettingsWindow.save()` 照舊一次讀晒所有
  page 嘅 control 再 `self._store.replace(cfg)`；`apply_cfg`、`test_mic`、
  `_MicTest`、`_ModelInstall` 嘅行為唔郁。
- **保留 `SettingsWindow` 上嘅 page object 同名同主要 control 名**
  （`general_page.autostart`、`recording_page.device`、`language_page.language`/
  `trad`/`output`、`model_page.model`/`compute`、`appearance_page.theme`/
  `accent_button`、`models_page.search`/`rows` 等）：`test_settings_gui.py`
  同 `save()` 都以佢哋為 seam。新 tab 之下，`appearance_page` 可以係
  `general_page` 嘅 alias，舊 test 唔使逐個改。
- **Top bar / tabs 實作**：一個 `_PillTab` widget（或 `QPushButton`
  checkable）＋ `QStackedWidget`。四個 tab：`聽寫`、`錄音`、`模型`、`外觀`。
  唔用 `navigationInterface` 做主導航；如果保留 `FluentWindow`，要收起
  navigation，或者直接用 `QWidget` window + 自繪 title bar 風格。
- **Tile 實作**：一個 `_Tile(QFrame)`（radius 16、border、padding 22/18、
  caption/value/helper 三層）＋ `_SettingTile` 變體；2 欄
  `QGridLayout`，columnStretch 1:1，gap 14px。Caption/value 用
  qfluentwidgets `CaptionLabel`/`StrongBodyLabel` 或帶 palette 色嘅
  `QLabel`；**唔可以**用 raw `QLabel` 而冇 palette（就係第一輪隱形字
  嘅根因）。
- **Palette / token**：一個 `_PALETTE` dict 或者 `_theme_colors()` helper
  出 dark/light 兩套值；theme 切換時 refresh 所有 widget 嘅
  stylesheet。Default accent `#22D2FF`。
- **Window**：`resize(1000, 700)`、`setMinimumSize(940, 640)`；top bar
  64px；content 左右 36px；footer 56px。每個 tab 內容用
  `QScrollArea`（`setWidgetResizable(True)`），內容最多 1200px 闊或填滿。
  唔靠 `addStretch(1)` 撐高度。
- **Footer**：同上一版 spec 一樣 —— window-level `QFrame`，
  `dirty_label`、`revert_button`、`save_button`；dirty 追蹤、Ctrl+S、
  close 確認。**舊嘅每頁 `page.save_button` 刪走**；呢個係刻意推翻
  `EveryEditablePageSaveTest` / `DeliveryModePersistTest` 嘅 pinned
  contract（每頁一個掣係第一輪為修「改完冇儲存」而加）。新 contract：
  同一個 footer 喺每個 tab 都見到、都撳到；照樣覆蓋「喺語言 tab 改完
  照存到」嘅 regression test，只係改為撳 footer 個 `save_button`。
- **Hotkey tile**：`HotkeyCapture` 沿用（保留 `combo()`/`set_combo()`），
  外觀改成 keycaps；撳 `更改 →` 進入 capture。Capture 期間其他 tab／footer
  仍然 work。
- **Mic tile**：沿用 `_MicTest`、`_MicSignals`、`_test_state`；
  `meter` 仍然係 `_MicTest` 接收 signal 嘅目標（或者傳一個 setValue
  介面）；狀態色用 palette success/accent，唔用 hex。
- **Model library**：沿用 `mm.search`、`_make_row`、`_on_install_btn` 等
  邏輯，只改視覺：`SearchLineEdit`、row 用 B palette、status chip 用
  theme token、install/delete 按鈕用 qfluentwidgets `PushButton`。
- **唔改資料流**：`ui.theme`/`ui.accent` 仍係 `setTheme`/`setThemeColor`；
  `_apply_theme_policy` 開窗先 apply 一次。ColorSettingCard 揀完唔即刻
  寫，跟 footer save。
- **QSS**：唔用 raw hex 散落 component；統一由 palette 出。qfluentwidgets
  現成控件如果要換色，用 `setCustomStyleSheet(widget, light_qss, dark_qss)`
  或者 palette-driven style function。

## Testing Decisions

- 好嘅 test：唔驗 pixel，驗得到嘅 layout invariant 同 user-visible
  behaviour。用現有 `QT_QPA_PLATFORM=offscreen` + `test_settings_gui.py`
  嘅 `_ensure_app()` pattern，新增 `SettingsLayoutSmokeTest`：
  1. 冇可見嘅 sidebar icon rail；top bar 有四個 pill tab（聽寫／錄音／
     模型／外觀），撳每個 tab 會切換 `QStackedWidget` 當前頁。
  2. 聽寫 tab 有六塊 tile（或至少包含 熱鍵、麥克風、語言、繁體、輸出、
     模型 六個值）；每個 tile 嘅 caption/value 文字係可見同非空。
  3. 每個 tab 內容係 `QScrollArea` 入面；`win.sizeHint().height() < 900`。
  4. 成個 window 得一個 `save_button`（window-level footer），初時
     disabled；改一個 control 後 enabled；`save()` 後 disabled 同
     settings.json 更新。
  5. 改完嘢切 tab 再返嚟，值同 dirty 狀態仍在。
  6. 有 dirty 改動時 `closeEvent` 會問（可以 mock `QMessageBox`）。
  7. 所有舊 `SettingsWindow.save()` behaviour tests（autostart、delivery、
     model compute、theme/accent round-trip）維持綠。
- 改舊 contract 嘅 test：`EveryEditablePageSaveTest`（expect 5 個
  `page.save_button`）同 `DeliveryModePersistTest`
  （`language_page.save_button`）改寫成「footer `save_button` 喺每個 tab
  都撳到」＋原有保存行為。
- 唔用 OCR／不比 screenshot；字體 rendering 會受環境影響。手動驗收就係
  開真窗 100%/200% DPI、dark/light 截圖，確認每個 tile label 都睇到、
  冇斷字、冇 scrollbar 時都唔會留白多過一屏。
- Prior art：`test_settings_gui.py` 已有 offscreen `SettingsWindow` tests
  （`ModelManagerPageSmokeTest`、`AutostartSwitchSaveTest`...），沿用其
  `_ensure_app()`/temp-dir pattern。

## Out of Scope

- Bubble（ADR-0003 擱置）、tray 選單、LogViewerWindow、任何非設定視窗嘅 UI。
- 改任何設定嘅語意／schema key／default；加新 setting 或新功能（包括
  top bar 個「準備好」只係顯示現有狀態，唔係新 backend 功能）。
- 換 toolkit（唔用 Qt WebEngine／electron／Tk）、加新 dependency、自製 theme
  engine。沿用 ADR-0002 嘅 qfluentwidgets。
- 全面 i18n／翻譯框架；今次只係把現有英文 raw token 轉做廣東話 display。
- 加減 animation、聲效、onboarding 教學。
- 高對比模式／screen reader 全套 audit（只做基本 accessible name 同 tab 順序）。
- 重新設計「模型管理」嘅下載／轉換／刪除邏輯。只改佢嘅外觀同位置。
- 保留舊 Windows 11 sidebar 版面（Variant A）或精簡排印（Variant C）；
  兩者只留喺 throwaway prototype branch。

## Further Notes

- **Verdict（2026-12-18）**：用家跑咗 prototype 之後答「我prefer B」→
  **Variant B「控制中心」勝出**。理由：用家冇另外講；按佢嘅選擇記錄為
  「揀 B」。A（Windows 11 設定頁）同 C（精簡排印）落選，只留喺
  `prototype/settings-gui-redesign` branch（`2190975`）做 primary source。
- 呢個係第二輪：第一輪 `.scratch/settings-gui-modern/spec.md` 嘅
  qfluentwidgets 方向唔推翻，今次係將「只係換咗殼」嗰部分補完，並由
  sidebar 設定頁改為 B 嘅控制中心。ADR-0002 仍然有效（另加 2026-12-18
  amendment，記錄 Variant B 嘅 palette/token QSS 層），冇新 ADR。
- 實際審查用嘅臨時截圖同量測腳本喺 `.tmp/ui-audit/`（untracked，唔會
  入 commit）；度到嘅舊版數字：window 760×1036、sizeHint 1104、nav 48px、
  general card 693×63、label col 335 / control col 334、儲存 button
  693×32、raw QLabel palette #ffffff。
- Prototype：branch `prototype/settings-gui-redesign` —
  `prototype_settings_gui.py`、`.scratch/settings-gui-redesign/prototype.md`、
  3 張 shot。可以直接跑：
  `.venv\Scripts\python.exe .tmp\settings-gui-prototype\prototype_settings_gui.py --variant B`
  （worktree 已經 set 好；`← →` 或 `?variant=A|B|C` 切換）。
- 上一輪留低嘅 `_HAS_GUI` guard、standalone `python settings_gui.py`
  入口、`serve()` 嘅單一 GUI thread model、`SettingsWindow` 用
  `config_store.for_path` 嘅做法全部保留——只改 layout。
- `test_settings_gui.py` 有幾個 test hard-code 舊 widget 嘅 attribute
  （`save_button` 等）；預計要一齊改，改動範圍已列喺 Testing Decisions。
- 做完之後要跑全部 `python -m pytest -q`（至少 `test_settings_gui.py`）
  同截圖 by hand 對一次 dark/light。
