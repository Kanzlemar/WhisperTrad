# 05: 外觀 tab — 主題、強調色、開機自啟動 tiles，主題切換帶動全窗

**What to build:** 用 B tile 語言做「外觀」tab：主題三選（跟隨系統／淺色／
深色）、強調色（swatch，可重設返 `#22D2FF`）、開機自啟動 switch（初時反映
實際 applied state，儲存時照舊 apply_intent）。切換主題或強調色要令成個
控制中心（所有 tab、top bar、tiles、footer）即時用新 palette 重新上色，
唔使重開；`ui.theme`／`ui.accent` 儲存格式不變。

**Blocked by:** 02 — 聽寫 dashboard（palette 同 tile 元件）

**Status:** ready-for-agent

- [ ] 外觀 tab 有主題、強調色、開機自啟動三塊 tile；主題顯示值係友善
      廣東話（跟隨系統／淺色／深色）。
- [ ] 改主題（light／dark／system）或 accent 後，成個 window 所有 tab、
      top bar、tiles、footer 即時用新 token 上色；儲存後 reopen 仍然係
      新 theme／accent。
- [ ] 開機自啟動 tile 初時反映實際 applied state（Run key 或 Task
      Scheduler）；儲存時照舊 apply_intent，失敗出 InfoBar 而 window 仍可用。
- [ ] 兩個 theme 下所有 tile 文字可讀；`AutostartSwitchSaveTest` 同
      theme／accent round-trip tests 全綠。
