# 03: 待命模式 — 用戶主動開嘅 warm stream（條件性）

**What to build:** 一個 tray 開關,用戶開咗之後 app 保持一條低成本
咪高峰 stream,令撳 Ctrl+Win 到開始收音 ≤0.5 秒;唔開嘅話完全冇 stream
開住、mic 燈熄。呢個係「USB endpoint 由睡眠喚醒無法喺 user-mode 加速」
嘅唯一解法。

**Blocked by:** 01 (量度要先證實歸因), 02 (待命模式建喺非同步 open 之上)

**Status:** blocked — waiting on the ticket 01 measurement (device wake vs
ladder vs enumeration). Not implemented, by design.

> **Conditional:** 只有 ticket 01 證實 10 秒坐喺「device 喚醒」
> (`open@native` >70% 且其他 host API 冇更快路)才實作。若歸因落喺
> ladder / enumeration / WASAPI engine,本 ticket 取消,對應 ADR-0008
> 改為 Superseded。

- [ ] Tray 選單有「待命模式」toggle,預設關,以 checkmark 顯示狀態
- [ ] Armed 時:撳 Ctrl+Win → `RECORDING` ≤0.5 秒(以 idle ≥15 分鐘後
      至少 3 次測試證明)
- [ ] Unarmed 時:完全冇 input stream 開住(工作管理員/Windows mic
      指示器確認)
- [ ] 待命期間嘅 audio 寫入固定長度 ring buffer;撳熱鍵時丟棄 pre-roll,
      交付內容由 keydown 起計
- [ ] idle 10 分鐘自動 disarm;`暫停錄音` 同退出 app 亦 disarm
- [ ] 待命沿用 settings 嘅裝置同採樣率,唔會靜靜轉 device
- [ ] 新增 test:自動 disarm、pause 會 disarm、pre-roll 被丟棄、
      armed 時 start 唔會再開第二次 stream
- [ ] 全套 test 綠
