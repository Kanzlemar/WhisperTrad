# Spec — 設定視窗 UI 現代化（第二輪）：由 Fluent 外殼到真・Windows 11 設定頁

Status: awaiting-review（未開工，等用家睇完先）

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
- **每頁一條 693×32 全闊青藍「儲存」bar。** 除模型管理外，六個 page 各自 repeat 同一個
  global save（`save()` 其實讀晒所有 page）。佢係成個視窗唯一嘅 primary
  action，大聲到壓過所有設定；又冇 disabled/dirty state，撳完得個 toast。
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

唔換 toolkit、唔加 dependency（ADR-0002 繼續有效）。用 qfluentwidgets 原生嘅
**SettingCard 家族＋SettingCardGroup** 重砌成個內容層，跟 Windows 11 設定頁
嘅版面語法：左邊有字嘅 sidebar、右邊一欄、頁題＋一句 description、分組
heading、一行一個 setting、控制項右對齊。同時把七個頁收做四個 task-based
頁，全視窗只留一條 footer 儲存 bar。

### 版面規則（決定咗）

- **Window / sidebar**：預設 1000×700，最小 880×600。`setExpandWidth(220)`
  同 `setMinimumExpandWidth(880)`，令 sidebar 默認展開、icon 同文字都見到
  （唔再係 48px icon rail）。Sidebar 順序：一般 → 聽寫 → 錄音 → 模型。
- **Page frame**：每頁一個 `ScrollArea`，page content 最闊 660px、左右
  margin 36px、上下 28px。內容唔夠都唔會拉高個窗；內容多就喺頁內捲。
  頁頂用 `TitleLabel`（28px 級）＋一句 `BodyLabel` description。
- **Setting row**：一律用 `SettingCard` 家族（`SwitchSettingCard`、
  `ComboBoxSettingCard`、`ColorSettingCard`、`PushSettingCard`，或者薄薄
  自訂一個 `SettingCard` 裝 HotkeyCapture／試咪）。每行：20px icon →
  title（14px、semibold）→ 一句 content（12px secondary）→ 右邊 control。
  行高 64–72px，control 固定 200–280px 闊，唔再拉滿／置中。唔用
  `QGridLayout` 手砌、唔用 raw `QLabel`、唔用 inline `setStyleSheet`。
- **分組**：用 `SettingCardGroup` 包住相關 row（組名例：「啟動」「外觀」
  「聽寫方式」「模型選擇」）；組與組之間 28px，頁題到第一組 24px。
  字級／顏色全部由 qfluentwidgets theme token 嚟，dark theme 要過。
- **一個 footer，唔再每頁一個儲存掣**：窗底一條固定的 footer bar，所有頁
  都見到。右邊 `還原變更`（次要）＋`儲存變更`（Primary，未改嘢時
  disabled），左邊 dirty 狀態字（「有未儲存嘅改動」／「所有改動已儲存」）。
  Ctrl+S 儲存；有未存改動時關窗要問「儲存／唔儲存／取消」。成功照舊出
  InfoBar。舊嘅六個 `page.save_button` 刪走。
- **文案**：可見文字一律廣東話；技術名（CUDA、Ctrl+V、Whisper）先照英：
  `On/Off` → `開/關`；`Mic 測試` → `試咪`；`system/cuda/auto` 顯示做
  「跟隨系統／顯示卡（CUDA）／自動偵測」而 `userData` 數值不變。
- **無障礙**：每個 control 有 `setAccessibleName`／同 label 關聯；tab 順序
  由頁頂落到頁底；focus ring 用 qfluentwidgets 預設；狀態唔可以只靠
  顏色（一定有文字）。

### 新資訊架構（7 頁 → 4 頁）

| 新頁 | 分組 | 由舊頁搬入 |
|---|---|---|
| **一般** | 啟動：開機自啟動 · 外觀：主題、強調色 | 一般 ＋ 外觀 |
| **聽寫** | 聽寫方式：聽寫熱鍵、語言、簡體 → 香港繁體 · 輸出：輸出方式 | 熱鍵 ＋ 語言 |
| **錄音** | 麥克風：錄音裝置 · 試咪：試咪掣、live meter、狀態 | 錄音 |
| **模型** | 使用中：模型狀態 · 模型選擇：模型、運算裝置 · 模型庫：搜尋＋清單 | 模型 ＋ 模型管理 |

重點：唔好再七個近乎空白嘅 top-level 頁（「一般」得一個 switch、「熱鍵」
得一個掣），亦唔好將「模型」同「模型管理」兩個差唔多名嘅 page 擺隔籬。
合併後每一頁都有 2–4 組真係相關嘅設定。

頁面細節：

- **一般**：`開機自啟動` 一行 switch；`外觀` 組：`主題` 三選（跟隨系統／
  淺色／深色）＋ `強調色` ColorSettingCard（一個 swatch，可重設返 #22D2FF）。
- **聽寫**：`聽寫熱鍵` 一行自訂 card（沿用 HotkeyCapture，撳入去再㩒新
  組合，顯示 `Ctrl + Win`）；`語言` 五個顯示值：自動偵測／廣東話／
  中文（簡體）／中文（繁體）／English，儲存值照舊 `auto`/`yue`/`zh-CN`/
  `zh-TW`/`en`；`簡體 → 香港繁體` switch；`輸出方式` 兩個顯示值。
- **錄音**：`錄音裝置` combo（`default` 顯示「預設麥克風」）；`試咪` 唔再
  係一粒全闊 button —— 係一張 SettingCard：右邊「試咪」掣，下面一條
  accent 色 live meter＋一句狀態字（錄緊／播緊／完成），狀態字用
  theme-aware 嘅顏色，唔用 hex。行為（錄 3 秒、播返、RMS meter）不變。
- **模型**：頁頂一個「使用中」摘要（模型名大字＋`CUDA · float16 · 本機`
  一行 subtitle）；`模型選擇`：`模型` combo、`運算裝置` combo；
  `模型庫`：用 qfluentwidgets `SearchLineEdit` 嘅搜尋列＋一行一個
  模型 row（名、一句 description、size、狀態 chip、右邊一個 安裝/取消/
  刪除掣），row 之間有 1px separator，成個列表喺 ScrollArea 入面。
  自訂 repo 安裝嘅現有流程保留（擺喺模型庫底部，唔搶眼）。

## User Stories

1. As a user, I want a sidebar with readable text labels, so that I know
   where each section is without guessing icons.
2. As a user, I want every page to have a clear title and one-line
   description, so that I understand what belongs there.
3. As a user, I want every setting to sit in a consistent row (name,
   explanation, control), so that the page reads like a real settings app.
4. As a user, I want field labels to be visible in both light and dark
   themes, so that I can tell what I am changing.
5. As a user, I want a normal-size window that scrolls only when needed, so
   that there is no giant blank page and no clipped model list.
6. As a user, I want one obvious save action for the whole window instead
   of a giant button on every page, so that it is clear what is saved.
7. As a user, I want the save button disabled until I change something, so
   that I know whether I have unsaved edits.
8. As a user, I want a warning when closing with unsaved changes, so that I
   do not lose work.
9. As a user, I want related settings grouped on one page (hotkey and
   language together, model choice and model library together), so that I
   do not hunt across seven nearly-empty pages.
10. As a user, I want to see the current model and device clearly, so that
    I know what WhisperTrad is actually running.
11. As a user, I want the model library to be scannable and scrollable,
    with consistent rows, so that I can find and install a model.
12. As a user, I want display text in natural Cantonese rather than raw
    lowercase tokens, so that the UI does not look like a debug screen.
13. As a user, I want theme and accent choices to persist and apply to
    every page, so that the window matches my Windows.
14. As a user, I want the mic test status to stay readable in either theme,
    so that I can tell whether it is recording or playing back.
15. As a user, I want keyboard tab order and visible focus to work, so that
    I can set everything without reaching for the mouse.
16. As a developer, I want the redesign to use only qfluentwidgets (no new
    dependency), so that packaging stays as it is.
17. As a developer, I want the existing SettingsWindow page/widget handles
    and save() behaviour kept, so that the settings and mic-test tests stay
    the seam.
18. As a developer, I want the layout rules pinned by offscreen smoke
    tests, so that the old broken grid cannot silently come back.

## Implementation Decisions

- **只改 `settings_gui.py` 嘅呈現層，唔改 settings schema、defaults、
  validation、save 落盤格式。** `SettingsWindow.save()` 照舊一次讀晒所有
  page 嘅 control 再 `self._store.replace(cfg)`；`apply_cfg`、`test_mic`、
  `_MicTest`、`_ModelInstall` 嘅行為唔郁。
- **保留 `SettingsWindow` 上嘅 page object 同名同主要 control 名**
  （`general_page.autostart`、`recording_page.device`、`language_page.language`/
  `trad`/`output`、`model_page.model`/`compute`、`appearance_page.theme`/
  `accent_button` 等）：`test_settings_gui.py` 同 `save()` 都以佢哋為 seam。
  新分頁之後，`appearance_page` 可以係 `general_page` 嘅 alias，舊 test 唔使
  逐個改。
- **SettingCard 實作**：`SettingCardGroup` / `SettingCard` 係內置元件直接用；
  hotkey capture、試咪 meter 呢兩個自訂 control 用一個薄 `SettingCard`
  subclass（左 icon/title/content，右 widget，padding 跟返 component 預設）。
  全部 label 用 qfluentwidgets 嘅 `BodyLabel`/`CaptionLabel`/`StrongBodyLabel`，
  唔可以有 raw `QtWidgets.QLabel` 做 setting label。唔用 QSS hex 色；狀態色用
  `themeColor()` 或 component 已有 semantic colour。
- **Sidebar**：`self.navigationInterface.setExpandWidth(220)`、
  `setMinimumExpandWidth(880)`（qfluentwidgets 1.11.3 `NavigationPanel`
  預設 1008 就係 760 窗會 collapse 嘅原因）。Default window `resize(1000,700)`；
  `setMinimumSize(880,600)`。`FluentWindow` 本身嘅 Mica／圓角照舊。
- **Page layout**：一個 `ScrollArea` per page（`setWidgetResizable(True)`），
  content widget `setMaximumWidth(660)`＋左右 36px margin。頁題行用
  `TitleLabel`、下面一句 `BodyLabel`；section 用 `SettingCardGroup`。
  冇 `QVBoxLayout.addStretch(1)` 喺內容下面（唔係靠 stretch 撐空白）。
- **Footer**：`SettingsWindow` level 一個 `QFrame`（`setObjectName("saveFooter")`），
  放喺 stacked widget 下面，所以每一頁都見到同一個。入面有
  `dirty_label`、`revert_button`（`PushButton("還原變更")`）、
  `save_button`（`PrimaryPushButton("儲存變更")`）。任何 control 嘅
  change signal → `_refresh_dirty()`：同最後一次 stored cfg 比，唔同就
  enabled 同出「有未儲存嘅改動」。`Ctrl+S` = save。`closeEvent` 有 dirty
  就 `QMessageBox` 三選一。成功後 `InfoBar.success("已儲存", ...)` 照舊。
- **舊 per-page 儲存掣刪走**：呢個係刻意推翻 `EveryEditablePageSaveTest`
  同 `DeliveryModePersistTest` 嘅 pinned contract（嗰時為咗修「改完嘢冇
  儲存」嘅 bug，所以每頁加一個掣）。新 contract：同一個 footer 喺每一頁
  都可見、都可撳；照樣覆蓋「喺語言頁改完嘢照存到」嘅 regression test，
  只係改為撳 footer 個 `save_button`。相關 test 要一齊改。
- **文案**：`SwitchButton.setOnText("開")` / `setOffText("關")`；語言選項
  用 display text + `userData` 存 internal value；`recording.device` 嘅
  `default` 顯示「預設麥克風」。其餘 copy 一律用「你」、句尾用廣東話口語
  句（跟返現有 labels），唔用書面語。
- **唔改資料流**：`ui.theme`/`ui.accent` 仍係 `setTheme`/`setThemeColor`；
  `_apply_theme_policy` 開窗先 apply 一次。ColorSettingCard 揀完唔即刻寫，
  跟 footer save。
- **QSS 禁令**：刪走現有 `_test_state` 嘅 `setStyleSheet("color: ...")` 同
  model manager 嘅 #16a34a 等硬碼。狀態用 component 自帶 semantic 色同
  文字；唔得都要用 `qfluentwidgets.common.style_sheet.themeColor`。

## Testing Decisions

- 好嘅 test：唔驗 pixel，驗得到嘅 layout invariant 同 user-visible
  behaviour。用現有 `QT_QPA_PLATFORM=offscreen` + `test_settings_gui.py`
  嘅 `_ensure_app()` pattern，新增 `SettingsLayoutSmokeTest`：
  1. default window 寬 ≥ 880 時 `navigationInterface.width() ≥ 200`，nav
     item 有可見文字（唔係 48px icon rail）。
  2. 每個 page 係 `ScrollArea` 入面；`win.sizeHint().height() < 900`（唔會再
     被撑到 1036）；`verticalScrollBar().maximum() == 0` 對基本空白 state。
  3. page body 裏面冇 `type(w).__name__ == "QLabel"` 嘅可見 setting label
     （唔會再出 #ffffff on white 隱形字）。
  4. 成個 window 得一個 `save_button`（window-level footer），初時
     disabled；改一個 combo 後 enabled；`save()` 後 disabled 同 settings.json
     更新。
  5. 有 dirty 改動時 `closeEvent` 會問（可以 mock `QMessageBox`）。
  6. 所有舊 `SettingsWindow.save()` behaviour tests（autostart、delivery、
     model compute、theme/accent round-trip）維持綠。
- 改舊 contract 嘅 test：`EveryEditablePageSaveTest`（expect 5 個
  page.save_button）同 `DeliveryModePersistTest`（`language_page.save_button`）
  改寫成「footer `save_button` 喺每一頁都撳到」＋原有保存行為。
- 唔用 OCR／不比 screenshot；字體 rendering 會受環境影響。手動驗收就係開
  真窗 100%/200% DPI、light/dark 截圖，確認每個 label 都睇到、冇斷字、
  冇 scrollbar 時都唔會留白多過一屏。
- Prior art：`test_settings_gui.py` 已有 offscreen `SettingsWindow` tests
  （`ModelManagerPageSmokeTest`、`AutostartSwitchSaveTest`...），沿用其
  `_ensure_app()`/temp-dir pattern。

## Out of Scope

- Bubble（ADR-0003 擱置）、tray 選單、LogViewerWindow、任何非設定視窗嘅 UI。
- 改任何設定嘅語意／schema key／default；加新 setting 或新功能。
- 換 toolkit（唔用 Qt WebEngine／electron／Tk）、加新 dependency、自製 theme
  engine。沿用 ADR-0002 嘅 qfluentwidgets。
- 全面 i18n／翻譯框架；今次只係把現有英文 raw token 轉做廣東話 display。
- 加減 animation、聲效、onboarding 教學。
- 高對比模式／screen reader 全套 audit（只做基本 accessible name 同 tab 順序）。
- 重新設計「模型管理」嘅下載／轉換／刪除邏輯。只改佢嘅外觀同位置。

## Further Notes

- 呢個係第二輪：第一輪 `.scratch/settings-gui-modern/spec.md` 嘅
  qfluentwidgets 方向唔推翻，今次係將「只係換咗殼」嗰部分補完。ADR-0002
  仍然有效，冇新 ADR。
- 實際審查用嘅臨時截圖同量測腳本喺 `.tmp/ui-audit/`（untracked，唔會
  入 commit）；度到嘅數字：window 760×1036、sizeHint 1104、nav 48px、
  general card 693×63、label col 335 / control col 334、儲存 button
  693×32、raw QLabel palette #ffffff。
- 上一輪留低嘅 `_HAS_GUI` guard、standalone `python settings_gui.py`
  入口、`serve()` 嘅單一 GUI thread model、`SettingsWindow` 用
  `config_store.for_path` 嘅做法全部保留——只改 layout。
- `test_settings_gui.py` 有幾個 test hard-code 舊 widget 嘅 attribute
  （`save_button` 等）；預計要一齊改，改動範圍已列喺 Testing Decisions。
- 做完之後要跑全部 `python -m pytest -q`（至少 `test_settings_gui.py`）
  同截圖 by hand 對一次 light/dark。
- **UI prototype（throwaway，未定案）**：branch `prototype/settings-gui-redesign`
  — `prototype_settings_gui.py` + `.scratch/settings-gui-redesign/prototype.md`
  + 3 張 shot。睇：`git switch prototype/settings-gui-redesign`，跑
  `.venv\Scripts\python.exe prototype_settings_gui.py`（`← →` 或
  `?variant=A|B|C` 切 A 設定頁 / B 控制中心 / C 精簡排印）。
