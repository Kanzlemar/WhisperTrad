# 01: 控制中心外殼：pill tabs、四個 tab、全窗一條儲存 footer

**What to build:** 打開設定視窗，見到嘅係控制中心外殼而唔再係 sidebar：頂部
brand ＋ 四個 pill tab（聽寫／錄音／模型／外觀），active tab 清楚；內容用
stacked 頁切換；現有七頁嘅所有設定都搬入對應 tab 而且照舊可改。窗底一條
固定 footer（左：儲存狀態字；右：「還原變更」＋「儲存變更 →」），未改嘢
時 disabled，改咗任何 tab 嘅 control 就 enabled。Ctrl+S 儲存；有未存改動
時關窗要問「儲存／唔儲存／取消」；儲存照舊出 InfoBar。舊每頁儲存掣刪走。
視窗預設 1000×700、最小 940×640。

呢張係 tracer bullet：外殼、導航、dirty／儲存生命週期、現有 control 搬遷
同 tests 一齊落地；tile 視覺留返 02–05。

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] 視窗一開係控制中心外殼：頂部 brand ＋ 四個 pill tab（聽寫／錄音／模型／
      外觀），active tab 有清楚視覺狀態；冇 sidebar icon rail；撳 tab 切換內容；
      視窗 default 1000×700、最小 940×640，唔會被內容撐高。
- [ ] 現有七頁嘅所有設定仍可達可改：開機自啟動；主題、強調色；聽寫熱鍵；
      語言、簡體→香港繁體、輸出方式；錄音裝置、試咪、音量 meter；模型、
      運算裝置、模型狀態；模型管理（搜尋、清單、安裝／取消／刪除、自訂
      repo）。搬遷後 `save()` 仍然讀到同一批 control 並寫返原本 schema 值。
- [ ] 全窗只有一條 footer `save_button`；初時 disabled；任何 tab 改任何
      control 後 enabled，狀態字變「有未儲存嘅改動」；「還原變更」還原到
      上次儲存值並清 dirty；儲存成功後 disabled、狀態字「所有改動已儲存」、
      InfoBar 照舊、reopen 見到新值。
- [ ] 未儲存改動下切 tab 再返嚟，值同 dirty 狀態仍在；Ctrl+S = 儲存；
      dirty 時關窗出三選一（儲存／唔儲存／取消）。
- [ ] 舊每頁儲存掣刪走；`EveryEditablePageSaveTest` 同
      `DeliveryModePersistTest` 改寫成「同一 footer 喺每個 tab 都見到、
      都撳到」＋原有保存行為；其他 `SettingsWindow.save()` 行為 tests
      （autostart、model compute、theme/accent）維持綠。
- [ ] 新 offscreen layout smoke tests 釘住：四個 tab、切換、單一 footer、
      dirty → enabled → save → disabled、切 tab 保留改動。
