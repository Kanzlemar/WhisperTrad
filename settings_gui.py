# WhisperTrad Settings GUI (PySide6 + PyQt-Fluent-Widgets).
# Reads and writes the shared settings file through the config store, so the
# running main app (which shares the store in-process) picks changes up from
# the snapshot immediately. Not imported by the main app (which avoids the
# PySide6 dependency); run standalone, e.g.
#   python settings_gui.py [path-to-settings.json]
import os
import queue
import sys
import threading

import audio_io
import autostart
import config_store
import hotkey_chord
import model_hub
import model_manager as mm
import model_resolution as mr

from settings import (
    BRAND_ACCENT,
    DEFAULTS,
    LANGUAGES,
    VALID_MODEL_DEVICES,
    VALID_UI_THEMES,
    installed_entry,
    is_installed,
    start_at_login,
    ui_accent,
    ui_theme,
)

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "settings.json")


def _autostart_applied(cfg):
    """The startup channels' actual state; falls back to persisted intent.

    True when either the Run key or the Task Scheduler logon task is armed —
    the approval toggle can silently swallow the Run key (the Sep-2026
    incident), so the task is the tiebreaker, not the registry alone.
    """
    try:
        if autostart.is_enabled():
            return True
    except Exception:
        pass
    try:
        if autostart.task_is_enabled():
            return True
    except Exception:
        pass
    try:
        return start_at_login(cfg)
    except Exception:
        return False


def _have_gui():
    """True when PySide6 + qfluentwidgets are importable without error."""
    try:
        import PySide6  # noqa: F401
        import qfluentwidgets  # noqa: F401
        return True
    except Exception:
        return False


_HAS_GUI = _have_gui()


# ---- control-centre shell palette (ticket 01) ------------------------------
# One home for the shell's colour tokens. Ticket 02 extends this into the full
# dark-first tile palette; the shell chrome only reads resolved tokens from
# _palette() so no component carries raw hex of its own.
_PALETTE = {
    "dark": {
        "canvas": "#0B1220",
        "surface": "#141D2E",
        "border": "#2B3B53",
        "text": "#F1F5F9",
        "caption": "#7E8DA5",
        "accent": BRAND_ACCENT,
        "success": "#6EE7B7",
    },
    "light": {
        "canvas": "#F3F4F7",
        "surface": "#FFFFFF",
        "border": "#DDE1E8",
        "text": "#111827",
        "caption": "#6B7280",
        "accent": BRAND_ACCENT,
        "success": "#047857",
    },
}


def _is_hex_color(value):
    if not isinstance(value, str) or len(value) != 7 or not value.startswith("#"):
        return False
    try:
        int(value[1:], 16)
    except ValueError:
        return False
    return True


def _contrast_text(color):
    """Readable foreground for an accent fill (deep navy or white)."""
    channels = [int(color[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]

    def linear(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in channels)
    luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return "#062333" if luminance > 0.35 else "#FFFFFF"


def _palette(dark, accent=None):
    """Resolved shell palette: the token set for the theme + current accent."""
    tokens = dict(_PALETTE["dark" if dark else "light"])
    if _is_hex_color(accent):
        tokens["accent"] = accent
    tokens["on_accent"] = _contrast_text(tokens["accent"])
    return tokens


if _HAS_GUI:
    from PySide6 import QtCore, QtGui, QtWidgets  # noqa: F401
    from qfluentwidgets import (
        BodyLabel,
        CaptionLabel,
        ColorPickerButton,
        ComboBox,
        InfoBar,
        InfoBarPosition,
        PrimaryPushButton,
        PushButton,
        SwitchButton,
        StrongBodyLabel,
        Theme,
        isDarkTheme,
        setTheme,
        setThemeColor,
    )

    class _AccentPicker(ColorPickerButton):
        """ColorPickerButton whose programmatic setColor also announces a change.

        The stock widget only emits ``colorChanged`` from its dialog, so a
        scripted value change would otherwise bypass the footer's dirty
        tracking. The dialog path still works (a second emit for the same
        colour is harmless).
        """

        def setColor(self, color):
            previous = getattr(self, "color", None)
            super().setColor(color)
            if previous is not None and QtGui.QColor(previous) != self.color:
                self.colorChanged.emit(self.color)

    class HotkeyCapture(PrimaryPushButton):
        """A capture-style field: click, then press the new key combo."""

        comboChanged = QtCore.Signal(dict)

        def __init__(self, parent=None):
            super().__init__(parent)
            self._capturing = False
            self._combo = dict(DEFAULTS["hotkey"])
            self._mod_keys = []
            self._down = set()
            self.setCheckable(True)
            self.clicked.connect(self._start)
            self._render()

        def set_combo(self, combo):
            self._combo = dict(combo)
            self._render()
            self.comboChanged.emit(self.combo())

        def combo(self):
            return dict(self._combo)

        def _render(self):
            from PySide6.QtGui import QKeySequence
            vk = self._combo["vk"]
            if not vk:
                self.setText("㩒入新組合...")
                return
            parts = [label for flag, label in hotkey_chord.FLAG_LABELS.items()
                     if self._combo[flag]]
            base_flag = hotkey_chord.VK_MODIFIER_FLAG.get(vk)
            if base_flag and self._combo[base_flag]:
                pass  # the base key is that same modifier, already listed above
            else:
                name = QKeySequence(hotkey_chord.vk_to_qt_key(vk)).toString()
                parts.append(name if name else "?")
            self.setText(" + ".join(parts))

        def _start(self):
            self._capturing = True
            self._mod_keys = []     # distinct modifier keys pressed (in order)
            self._down = set()      # which modifier keys are currently held
            self.setText("㩒新組合...")

        def _modifier_vk(self, key):
            return hotkey_chord.qt_modifier_vk(key)

        def _finish(self, combo):
            self._combo = combo
            self._capturing = False
            self._mod_keys = []
            self._down = set()
            self.setChecked(False)
            self.setFocus()
            self._render()
            self.comboChanged.emit(self.combo())

        def keyPressEvent(self, event):
            if not self._capturing:
                return super().keyPressEvent(event)
            from PySide6.QtCore import Qt
            key = int(event.key())
            if self._modifier_vk(key):
                if key not in self._mod_keys:
                    self._mod_keys.append(key)
                self._down.add(key)
                return  # mod only; wait for a real key or for the chord to end
            combo = {
                "ctrl": bool(event.modifiers() & Qt.ControlModifier),
                "alt": bool(event.modifiers() & Qt.AltModifier),
                "shift": bool(event.modifiers() & Qt.ShiftModifier),
                "win": bool(event.modifiers() & Qt.MetaModifier),
                "vk": hotkey_chord.qt_key_to_vk(key),
            }
            self._finish(combo)

        def keyReleaseEvent(self, event):
            if not self._capturing:
                return super().keyReleaseEvent(event)
            key = int(event.key())
            if key not in self._down:
                return
            self._down.discard(key)
            if self._down:
                return
            # everything released and no real base key was pressed: the chord
            # IS the modifiers, so the last-pressed one is the base key and
            # every distinct modifier is a held flag.
            if len(self._mod_keys) < 2:
                return  # a lone bare modifier isn't a useful hotkey
            base_key = self._mod_keys[-1]
            flags = {"ctrl": False, "alt": False, "shift": False, "win": False}
            for k in self._mod_keys:
                flags[self._modifier_vk(k)[1]] = True
            vk = self._modifier_vk(base_key)[0]
            flags[self._modifier_vk(base_key)[1]] = True
            self._finish({"vk": vk, **flags})

    class _Page(QtWidgets.QWidget):
        """Base page: a scrollable card stack with a Cantonese title."""

        def __init__(self, title, win, parent=None):
            super().__init__(parent)
            self.win = win
            self.setObjectName(type(self).__name__)
            from qfluentwidgets import CardWidget, SubtitleLabel
            self._root = QtWidgets.QVBoxLayout(self)
            self._root.addWidget(SubtitleLabel(title))
            self._card = CardWidget(self)
            self._form = QtWidgets.QGridLayout(self._card)
            self._card.setLayout(self._form)

        def add_row(self, label_text, widget, row=None, hint=None):
            """Add a labelled row; `hint` renders as a small caption below it.

            ``hint`` may be text (rendered as a CaptionLabel) or an existing
            QWidget (added as-is, for live state labels).
            """
            label = BodyLabel(label_text)
            if row is None:
                row = self._form.rowCount() // 2
            r = row * 2
            self._form.addWidget(label, r, 0)
            self._form.addWidget(widget, r, 1)
            if hint:
                from qfluentwidgets import CaptionLabel
                cap = (hint if isinstance(hint, QtWidgets.QWidget)
                       else CaptionLabel(hint))
                self._form.addWidget(cap, r + 1, 0, 1, 2)

    class _GeneralPage(_Page):
        def __init__(self, win):
            super().__init__("一般", win)
            self.autostart = SwitchButton()
            self.autostart.setChecked(_autostart_applied(win.cfg))
            self.add_row("開機自啟動", self.autostart, row=0,
                         hint="登入 Windows 時自動開 WhisperTrad")
            self._root.addWidget(self._card)

    class _RecordingPage(_Page):
        def __init__(self, win):
            super().__init__("錄音", win)
            from qfluentwidgets import CaptionLabel
            self.device = ComboBox()
            self.device.addItems(win._device_names())
            wanted = win.cfg["recording"]["device"]
            idx = 0 if wanted in ("default", "") else self.device.findText(wanted)
            self.device.setCurrentIndex(idx if idx >= 0 else 0)
            self.add_row("錄音裝置", self.device, row=0,
                         hint="揀收邊度嚟嘅聲")
            self.test_mic_button = PrimaryPushButton("試咪")
            self.test_mic_button.clicked.connect(win.test_mic)
            self.test_status = CaptionLabel("㩒一下「試咪」：錄 3 秒再播返出嚟")
            self.test_status.setObjectName("MicTestStatus")
            self.add_row("Mic 測試", self.test_mic_button, row=1,
                         hint=self.test_status)
            self.meter = QtWidgets.QProgressBar()
            self.meter.setRange(0, 100)
            self.meter.setValue(0)
            self.add_row("音量", self.meter, row=2,
                         hint="試咪時嘅輸入音量")
            self._root.addWidget(self._card)

        def _test_state(self, state):
            """Drive the mic-test indicator: idle | recording | playing | done."""
            if state == "idle":
                self.test_mic_button.setText("試咪")
                self.test_mic_button.setEnabled(True)
                self.test_status.setText("㩒一下「試咪」：錄 3 秒再播返出嚟")
                self.test_status.setStyleSheet("color: #7a7a7a;")
            elif state == "recording":
                self.test_mic_button.setText("錄緊…")
                self.test_mic_button.setEnabled(False)
                self.test_status.setText("● 錄緊「{meter}」── 講啲嘢，睇下個音量表".format(
                    meter=self.device.currentText() or "default"))
                self.test_status.setStyleSheet("color: #d43333;")
            elif state == "playing":
                self.test_mic_button.setText("播緊…")
                self.test_mic_button.setEnabled(False)
                self.test_status.setText("▶ 播返出嚟，聽下有冇聲")
                self.test_status.setStyleSheet("color: #0078d4;")
            elif state == "done":
                self.test_mic_button.setText("試咪")
                self.test_mic_button.setEnabled(True)
                self.test_status.setText("✔ 玩完 ── 想再試就㩒多次")
                self.test_status.setStyleSheet("color: #16a34a;")

    class _HotkeyPage(_Page):
        def __init__(self, win):
            super().__init__("熱鍵", win)
            self.hotkey = HotkeyCapture()
            self.hotkey.set_combo(win.cfg["hotkey"])
            self.add_row("聽寫熱鍵", self.hotkey, row=0,
                         hint="㩒入去再㩒新組合")
            self._root.addWidget(self._card)

    class _LanguagePage(_Page):
        def __init__(self, win):
            super().__init__("語言", win)
            self.language = ComboBox()
            self.language.addItems(list(LANGUAGES))
            self.language.setCurrentText(win.cfg["language"])
            self.add_row("語言", self.language, row=0,
                         hint="auto = 自動偵測")

            self.trad = SwitchButton()
            self.trad.setChecked(win.cfg["convert_to_traditional"])
            self.add_row("簡體 → 香港繁體", self.trad, row=1,
                         hint="開咗就轉做香港繁體")

            self.output = ComboBox()
            self.output.addItem("貼上 (Ctrl+V)", userData="paste")
            self.output.addItem("逐字打字", userData="type")
            self.output.setCurrentIndex(
                0 if win.cfg.get("delivery_mode", "paste") == "paste" else 1)
            self.add_row("輸出方式", self.output, row=2,
                         hint="貼上最快；逐字打字畀某啲 game")
            self._root.addWidget(self._card)

    class _ModelPage(_Page):
        def __init__(self, win):
            super().__init__("模型", win)
            self.model = ComboBox()
            opts = mr.preset_options_for(win.cfg)
            for preset_id in opts:
                self.model.addItem(mr.preset_label(preset_id, win.cfg),
                                   userData=preset_id)
            current_preset = win.cfg["model"].get("preset", mr.DEFAULT_PRESET)
            if current_preset in opts:
                self.model.setCurrentIndex(opts.index(current_preset))
            elif current_preset == "auto":
                self.model.addItem("Auto (legacy)", userData="auto")
                self.model.setCurrentIndex(self.model.count() - 1)
            self.add_row("模型", self.model, row=0,
                         hint="喺度揀聽寫模型")

            self.compute = ComboBox()
            self.compute.addItems(list(VALID_MODEL_DEVICES))
            self.compute.setCurrentText(win.cfg["model"]["device"])
            self.add_row("運算裝置", self.compute, row=1,
                         hint="cuda = 用顯示卡加速")
            self._root.addWidget(self._card)

            self.status_label = StrongBodyLabel(mr.backend_label(win.cfg))
            from qfluentwidgets import BodyLabel, CaptionLabel
            self._root.addWidget(BodyLabel("而家嘅模型"))
            self._root.addWidget(self.status_label)
            self._root.addWidget(CaptionLabel("模型改動下次聽寫起生效"))

    class _AppearancePage(_Page):
        def __init__(self, win):
            super().__init__("外觀", win)
            self.theme = ComboBox()
            self.theme.addItems(list(VALID_UI_THEMES))
            self.theme.setCurrentText(ui_theme(win.cfg))
            self.add_row("主題", self.theme, row=0,
                         hint="system = 跟 Windows 主題")

            self.accent_button = _AccentPicker(
                QtGui.QColor(ui_accent(win.cfg)), "強調色")
            self.add_row("", self.accent_button, row=1,
                         hint="揀一個 accent 色")
            self._root.addWidget(self._card)

    _TAB_LABELS = (("dictation", "聽寫"), ("recording", "錄音"),
                   ("model", "模型"), ("appearance", "外觀"))

    class _TabScroll(QtWidgets.QScrollArea):
        """A scroll area whose size hint never lets tall content stretch the window."""

        def sizeHint(self):
            return QtCore.QSize(940, 520)

        def minimumSizeHint(self):
            return QtCore.QSize(200, 120)

    class _TabPage(QtWidgets.QWidget):
        """One control-centre tab: a scroll area around a content column.

        Downstream tickets (02–05) put their tiles in ``content``/``column``;
        the window only ever shows this tab through ``tab_stack``.
        """

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setObjectName("TabPage")
            lay = QtWidgets.QVBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(0)
            self.scroll = _TabScroll(self)
            self.scroll.setObjectName("TabScroll")
            self.scroll.setWidgetResizable(True)
            self.scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
            self.scroll.setHorizontalScrollBarPolicy(
                QtCore.Qt.ScrollBarAlwaysOff)
            self.scroll.setStyleSheet(
                "QScrollArea { background: transparent; border: none; }"
                "QScrollArea > QWidget > QWidget { background: transparent; }")
            self.content = QtWidgets.QWidget()
            self.content.setObjectName("TabContent")
            self.column = QtWidgets.QVBoxLayout(self.content)
            self.column.setContentsMargins(36, 24, 36, 24)
            self.column.setSpacing(18)
            self.scroll.setWidget(self.content)
            lay.addWidget(self.scroll)

        def add_page(self, page):
            self.column.addWidget(page)

    class _PillTab(QtWidgets.QPushButton):
        """Checkable text-only pill used in the top bar (no icon rail)."""

        def __init__(self, text, parent=None):
            super().__init__(text, parent)
            self.setObjectName("PillTab")
            self.setCheckable(True)
            self.setAutoExclusive(False)
            self.setCursor(QtCore.Qt.PointingHandCursor)
            self.setAccessibleName(text)
            self.setMinimumHeight(32)
            self.setSizePolicy(QtWidgets.QSizePolicy.Fixed,
                               QtWidgets.QSizePolicy.Fixed)

    class SettingsWindow(QtWidgets.QWidget):
        """Control-centre settings window: top pill tabs, four tabs, one footer."""

        def __init__(self, cfg_path):
            super().__init__()
            self.setObjectName("SettingsWindow")
            self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
            self.cfg_path = cfg_path
            # The app's store when it already owns this file (an in-process
            # GUI save then updates the snapshot the hook reads); otherwise
            # a store of our own (standalone run, tests).
            self._store = config_store.for_path(cfg_path)
            cfg = self._store.get()
            adopted = mm.adopt_builtins(cfg)
            if adopted["model"]["installed"] != cfg["model"]["installed"]:
                self._store.replace(adopted)
            self.cfg = adopted
            self._apply_theme_policy()
            self.setWindowTitle("WhisperTrad 設定")
            self.setMinimumSize(940, 640)
            self.resize(1000, 700)
            self._loading = False
            self._saved_state = None
            self._build()

        def _apply_theme_policy(self):
            """Apply the persisted theme + accent before any page appears."""
            if ui_theme(self.cfg) == "light":
                setTheme(Theme.LIGHT)
            elif ui_theme(self.cfg) == "dark":
                setTheme(Theme.DARK)
            setThemeColor(ui_accent(self.cfg))
            if hasattr(self, "top_bar"):
                self._apply_shell_style()

        def _device_names(self):
            names = [d["name"] for d in audio_io.list_input_devices()]
            # One physical mic appears once per host API (MME/DirectSound/
            # WASAPI/WDM-KS); show unique names. resolve_device picks the
            # WASAPI variant when a name matches several, so order here just
            # needs to be stable, not authoritative.
            seen = set()
            uniq = []
            for name in names:
                if name not in seen:
                    seen.add(name)
                    uniq.append(name)
            return ["default"] + uniq

        def _build(self):
            # ---- window chrome: top bar / stacked tabs / one footer ----
            root = QtWidgets.QVBoxLayout(self)
            root.setContentsMargins(0, 0, 0, 0)
            root.setSpacing(0)

            self.top_bar = QtWidgets.QFrame(self)
            self.top_bar.setObjectName("TopBar")
            top = QtWidgets.QHBoxLayout(self.top_bar)
            top.setContentsMargins(36, 16, 36, 16)
            top.setSpacing(8)
            self.brand_label = QtWidgets.QLabel("WhisperTrad", self.top_bar)
            self.brand_label.setObjectName("BrandLabel")
            top.addWidget(self.brand_label)
            top.addSpacing(20)
            self.tabs = {}
            for key, label in _TAB_LABELS:
                tab = _PillTab(label, self.top_bar)
                tab.clicked.connect(
                    lambda _checked=False, k=key: self.select_tab(k))
                self.tabs[key] = tab
                top.addWidget(tab)
            top.addStretch(1)
            root.addWidget(self.top_bar)

            self.tab_stack = QtWidgets.QStackedWidget(self)
            self.tab_stack.setObjectName("TabStack")
            self.tab_stack.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                                         QtWidgets.QSizePolicy.Expanding)

            # ---- the existing seven page objects, re-homed into four tabs ----
            self.general_page = _GeneralPage(self)
            self.recording_page = _RecordingPage(self)
            self.hotkey_page = _HotkeyPage(self)
            self.language_page = _LanguagePage(self)
            self.model_page = _ModelPage(self)
            self.models_page = _ModelManagerPage(self)
            self.appearance_page = _AppearancePage(self)

            layout = {
                "dictation": [self.hotkey_page, self.language_page],
                "recording": [self.recording_page],
                "model": [self.model_page, self.models_page],
                "appearance": [self.general_page, self.appearance_page],
            }
            self.tab_pages = {}
            for key, _label in _TAB_LABELS:
                page = _TabPage()
                for child in layout[key]:
                    page.add_page(child)
                page.column.addStretch(1)
                self.tab_pages[key] = page
                self.tab_stack.addWidget(page)
            root.addWidget(self.tab_stack, 1)

            self.footer = QtWidgets.QFrame(self)
            self.footer.setObjectName("FooterBar")
            foot = QtWidgets.QHBoxLayout(self.footer)
            foot.setContentsMargins(36, 12, 36, 12)
            foot.setSpacing(12)
            self.dirty_label = QtWidgets.QLabel("所有改動已儲存", self.footer)
            self.dirty_label.setObjectName("DirtyLabel")
            foot.addWidget(self.dirty_label)
            foot.addStretch(1)
            self.revert_button = PushButton("還原變更", self.footer)
            self.revert_button.setObjectName("RevertButton")
            self.revert_button.clicked.connect(self.revert)
            foot.addWidget(self.revert_button)
            self.save_button = PrimaryPushButton("儲存變更 →", self.footer)
            self.save_button.setObjectName("SaveButton")
            self.save_button.clicked.connect(self.save)
            foot.addWidget(self.save_button)
            root.addWidget(self.footer)

            self._save_shortcut = QtGui.QShortcut(
                QtGui.QKeySequence("Ctrl+S"), self)
            self._save_shortcut.setContext(
                QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self._save_shortcut.activated.connect(self.save)

            self._wire_dirty_tracking()
            self._saved_state = self._snapshot()
            self.select_tab("dictation")
            self._apply_shell_style()
            self._refresh_dirty()

        # ---- tab navigation ----

        def select_tab(self, key):
            """Show one of the four tabs; unsaved edits stay in the widgets."""
            if key not in self.tab_pages:
                raise KeyError(key)
            self.current_tab = key
            self.tab_stack.setCurrentWidget(self.tab_pages[key])
            for other, tab in self.tabs.items():
                tab.setChecked(other == key)

        # ---- dirty tracking / revert ----

        def _snapshot(self):
            """The editable control values, as the save() schema reads them."""
            return {
                "device": self.recording_page.device.currentText(),
                "hotkey": self.hotkey_page.hotkey.combo(),
                "language": self.language_page.language.currentText(),
                "trad": self.language_page.trad.isChecked(),
                "output": self.language_page.output.currentData(),
                "preset": self.model_page.model.itemData(
                    self.model_page.model.currentIndex()),
                "compute": self.model_page.compute.currentText(),
                "theme": self.appearance_page.theme.currentText(),
                "accent": self.appearance_page.accent_button.color.name().upper(),
                "autostart": self.general_page.autostart.isChecked(),
            }

        def _apply_snapshot(self, state):
            """Put the controls back to a snapshot without marking dirty."""
            self._loading = True
            try:
                device = self.recording_page.device
                idx = device.findText(state["device"])
                device.setCurrentIndex(idx if idx >= 0 else 0)
                self.hotkey_page.hotkey.set_combo(state["hotkey"])
                self.language_page.language.setCurrentText(state["language"])
                self.language_page.trad.setChecked(bool(state["trad"]))
                output = self.language_page.output
                idx = output.findData(state["output"])
                output.setCurrentIndex(idx if idx >= 0 else 0)
                model = self.model_page.model
                idx = model.findData(state["preset"])
                if idx >= 0:
                    model.setCurrentIndex(idx)
                self.model_page.compute.setCurrentText(state["compute"])
                self.appearance_page.theme.setCurrentText(state["theme"])
                self.appearance_page.accent_button.setColor(
                    QtGui.QColor(state["accent"]))
                self.general_page.autostart.setChecked(bool(state["autostart"]))
            finally:
                self._loading = False

        def _wire_dirty_tracking(self):
            self.recording_page.device.currentIndexChanged.connect(
                self._on_control_changed)
            self.hotkey_page.hotkey.comboChanged.connect(
                self._on_control_changed)
            self.language_page.language.currentIndexChanged.connect(
                self._on_control_changed)
            self.language_page.trad.checkedChanged.connect(
                self._on_control_changed)
            self.language_page.output.currentIndexChanged.connect(
                self._on_control_changed)
            self.model_page.model.currentIndexChanged.connect(
                self._on_control_changed)
            self.model_page.compute.currentIndexChanged.connect(
                self._on_control_changed)
            self.appearance_page.theme.currentIndexChanged.connect(
                self._on_control_changed)
            self.appearance_page.accent_button.colorChanged.connect(
                self._on_control_changed)
            self.general_page.autostart.checkedChanged.connect(
                self._on_control_changed)

        def _on_control_changed(self, *_args):
            if self._loading:
                return
            self._refresh_dirty()

        def is_dirty(self):
            return self._snapshot() != self._saved_state

        def _refresh_dirty(self):
            dirty = self.is_dirty()
            self.save_button.setEnabled(dirty)
            self.revert_button.setEnabled(dirty)
            self.dirty_label.setText(
                "有未儲存嘅改動" if dirty else "所有改動已儲存")
            return dirty

        def revert(self):
            """Discard unsaved edits: controls go back to the last saved state."""
            self._apply_snapshot(self._saved_state)
            self._refresh_dirty()

        # ---- shell chrome palette (token-driven; no raw hex here) ----

        def _apply_shell_style(self):
            p = _palette(isDarkTheme(), ui_accent(self.cfg))
            self.setStyleSheet(
                "QWidget#SettingsWindow {{ background: {canvas}; }}"
                "QFrame#TopBar {{ background: {canvas}; }}"
                "QLabel#BrandLabel {{ color: {text}; font-size: 17px;"
                " font-weight: 700; }}"
                "QPushButton#PillTab {{ color: {caption}; background: transparent;"
                " border: none; border-radius: 16px; padding: 6px 16px;"
                " font-size: 13px; }}"
                "QPushButton#PillTab:hover {{ color: {text}; }}"
                "QPushButton#PillTab:checked {{ background: {accent};"
                " color: {on_accent}; font-weight: 700; }}"
                "QFrame#FooterBar {{ background: {surface};"
                " border-top: 1px solid {border}; }}"
                "QLabel#DirtyLabel {{ color: {caption}; font-size: 12px; }}"
                .format(**p))

        # ---- close confirmation ----

        def closeEvent(self, event):
            if self.is_dirty():
                answer = QtWidgets.QMessageBox.warning(
                    self, "未儲存嘅改動",
                    "有未儲存嘅改動。要唔要儲存先？",
                    QtWidgets.QMessageBox.StandardButton.Save
                    | QtWidgets.QMessageBox.StandardButton.Discard
                    | QtWidgets.QMessageBox.StandardButton.Cancel,
                    QtWidgets.QMessageBox.StandardButton.Save)
                if answer == QtWidgets.QMessageBox.StandardButton.Save:
                    self.save()
                    event.accept()
                    return
                if answer == QtWidgets.QMessageBox.StandardButton.Discard:
                    event.accept()
                    return
                event.ignore()
                return
            event.accept()

        def apply_cfg(self, cfg):
            """Persist a cfg mutated by a background worker (model installs)."""
            self._store.replace(cfg)
            self.cfg = cfg
            # A worker only touches model.installed; any unsaved control edits
            # the user has in the window stay dirty against the baseline.
            self._refresh_dirty()

        def save(self):
            cfg = self._store.get()  # validated snapshot, not a raw file read
            cfg["recording"]["device"] = self.recording_page.device.currentText()
            cfg["hotkey"] = self.hotkey_page.hotkey.combo()
            cfg["language"] = self.language_page.language.currentText()
            cfg["convert_to_traditional"] = self.language_page.trad.isChecked()
            cfg["delivery_mode"] = self.language_page.output.currentData()
            cfg["model"]["preset"] = self.model_page.model.itemData(
                self.model_page.model.currentIndex())
            cfg["model"]["device"] = self.model_page.compute.currentText()
            cfg["ui"]["theme"] = self.appearance_page.theme.currentText()
            cfg["ui"]["accent"] = self.appearance_page.accent_button.color.name().upper()
            cfg["general"]["start_at_login"] = self.general_page.autostart.isChecked()
            self._store.replace(cfg)
            self.cfg = cfg
            self._apply_theme_policy()
            # The controls now equal what is stored: the footer goes clean.
            self._saved_state = self._snapshot()
            self._refresh_dirty()
            try:
                autostart.apply_intent(
                    enabled=cfg["general"]["start_at_login"], sync_task=True)
            except Exception as e:
                InfoBar.error(
                    "開機自啟動設定唔到",
                    "設定已儲存，但登入自動開機未能套用：%s" % e,
                    parent=self, position=InfoBarPosition.TOP)
            InfoBar.success(
                "已儲存", "模型改動下次聽寫起生效。",
                parent=self, position=InfoBarPosition.TOP)

        def test_mic(self):
            """Record ~3s through the selected device; live metre; play back."""
            try:
                page = self.recording_page
                page._test_state("recording")
                process = _MicTest(
                    page.device.currentText(),
                    page.meter,
                    parent=self)
                process.signals.state.connect(page._test_state)
                process.signals.error.connect(self._mic_test_error)
                self._mic_process = process
                process.start()
            except Exception as e:
                InfoBar.error(
                    "試咪失敗", repr(e), parent=self,
                    position=InfoBarPosition.TOP)

        def _mic_test_error(self, msg):
            self.recording_page._test_state("idle")
            InfoBar.error(
                "試咪失敗", msg, parent=self,
                position=InfoBarPosition.TOP)

    class _MicSignals(QtCore.QObject):
        """Thread->GUI signal carrier for the mic test.

        The mic test runs on a plain ``threading.Thread`` with no Qt event
        loop, so ``QTimer.singleShot``/direct callback calls from that thread
        are silently lost. Emitting a Qt signal with a queued connection (the
        default for cross-thread receivers) delivers to the main loop instead.
        """

        meter = QtCore.Signal(float)   # RMS-derived level 0..100
        state = QtCore.Signal(str)     # recording | playing | done | idle
        error = QtCore.Signal(str)     # human-readable failure message

    class _MicTest:
        """A self-contained 3s mic test: capture, metre, play back.

        Drives audio_io's capture seam (``open_capture`` — the one owner of
        the open/native-rate-fallback/resample ladder), feeds a QProgressBar
        from captured RMS, then plays the take back through the system default
        output. Only the presentation (metre/playback/signals) lives here.
        Injectable hook points keep the logic testable without a sound card.
        """

        DURATION = 3.0

        def __init__(self, device, meter=None, parent=None, sleep=None,
                     open_stream=None, play=None, signals=None):
            self.device = device
            self.meter = meter
            self._sleep = sleep
            self._open_stream = open_stream
            self._play = play or self._default_play
            self.signals = signals or _MicSignals()
            if meter is not None:
                self.signals.meter.connect(meter.setValue)

        @staticmethod
        def _default_play(audio, samplerate):
            import sounddevice as sd
            sd.play(audio, samplerate)

        def start(self):
            import threading
            t = threading.Thread(target=self._run, daemon=True)
            t.start()

        def _run(self):
            import numpy as np
            from audio_io import Resampler, open_capture
            rate = 16000
            chans = []
            stream = None
            try:
                stream, opened = open_capture(self.device, rate,
                                              open_stream=self._open_stream)
                resampler = (Resampler(opened, rate)
                             if opened != rate else None)
                stream.start()
                self.signals.state.emit("recording")
                frames = int(rate * self.DURATION)
                collected = 0
                while collected < frames:
                    window = 128
                    chunk, status = stream.read(window)
                    if chunk is None or chunk.size == 0:
                        break
                    if resampler is not None:
                        chunk = resampler.process(chunk).astype(np.float32)
                    chans.append(chunk)
                    collected += len(chunk)
                    rms = float(np.sqrt(np.mean(chunk ** 2))) if chunk.size else 0.0
                    pct = min(100.0, (rms / 0.25) * 100.0)
                    self.signals.meter.emit(pct)
                    if self._sleep is not None:
                        self._sleep(window / rate)
                stream.stop()
            except Exception as e:
                self.signals.meter.emit(0.0)
                self.signals.state.emit("idle")
                self.signals.error.emit(str(e))
                return
            finally:
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
            audio = np.concatenate(chans).flatten() if chans else np.zeros(0, dtype="float32")
            if audio.size == 0:
                self.signals.state.emit("done")
                return
            self.signals.state.emit("playing")
            self._play(audio, rate)
            import time as _time
            _time.sleep(1.2)  # let the short take finish playing, then done
            self.signals.state.emit("done")


    class _ModelInstallSignals(QtCore.QObject):
        """Thread->GUI signal carrier for model downloads.

        The install runs on a plain ``threading.Thread``; Qt's queued
        connection (the cross-thread default) delivers these to the main loop,
        mirroring :class:`_MicSignals`.
        """

        progress = QtCore.Signal(int, int, str)  # done, total, status
        done = QtCore.Signal(dict)               # fully merged cfg
        error = QtCore.Signal(str)               # human-readable failure
        cancelled = QtCore.Signal()              # user aborted a download

    class _ModelInstall:
        """Runs model_manager.install on a background thread.

        Injectable backend / base_dir keep it testable without touching the
        network, matching _MicTest's pattern.
        """

        def __init__(self, cfg, spec, backend, signals=None,
                     base_dir=None, cancel=None):
            self.cfg = cfg
            self.spec = spec
            self.backend = backend
            self.signals = signals or _ModelInstallSignals()
            self.base_dir = base_dir
            self.cancel = cancel if cancel is not None else threading.Event()

        def request_cancel(self):
            self.cancel.set()

        def start(self):
            threading.Thread(target=self._run, daemon=True).start()

        def _run(self):
            try:
                cfg = mm.install(self.cfg, self.spec, self.backend,
                                 progress=self.signals.progress.emit,
                                 cancel=self.cancel, base_dir=self.base_dir)
            except Exception as e:
                if self.cancel.is_set():
                    self.signals.cancelled.emit()
                else:
                    self.signals.error.emit(str(e))
            else:
                self.signals.done.emit(cfg)

    class _ModelManagerPage(_Page):
        """模型管理: search the catalog, install/re-download, and delete models."""

        _STATUS_LABEL = {
            "resolving": "查緊…",
            "downloading": "下載緊…",
            "converting": "轉換緊…",
            "storing": "記錄緊…",
        }
        _PROGRESS_LABEL = {
            "resolving": "查緊 repo 資料…",
            "downloading": "下載緊 {pct}%…",
            "converting": "轉換緊做 CT2…",
            "storing": "記錄緊去設定…",
        }

        def __init__(self, win):
            super().__init__("模型管理", win)
            from qfluentwidgets import CardWidget, CaptionLabel
            self._backend = model_hub.HuggingFaceHub()
            self._entries = {}
            self.rows = {}
            self.installing = {}

            self.search = QtWidgets.QLineEdit()
            self.search.setPlaceholderText("搜尋: cantonese / 日文 / turbo …")
            self.search.setClearButtonEnabled(True)
            self.search.textChanged.connect(self.refresh)
            self._root.addWidget(self.search)

            self.hint = CaptionLabel("雙擊有下載連結管理模型; 安裝要上網, 完成後喺「模型」揀")
            self._root.addWidget(self.hint)

            self.list_card = CardWidget(self)
            self.list_layout = QtWidgets.QVBoxLayout(self.list_card)
            self.list_layout.setContentsMargins(12, 12, 12, 12)
            self.list_layout.setSpacing(8)
            self._root.addWidget(self.list_card)

            repo_row = QtWidgets.QHBoxLayout()
            self.repo_input = QtWidgets.QLineEdit()
            self.repo_input.setPlaceholderText("自訂 repo 安裝 (owner/name), e.g. openai/whisper-large-v3")
            self.repo_input.returnPressed.connect(self._install_custom)
            self.repo_button = PushButton("安裝")
            self.repo_button.clicked.connect(self._install_custom)
            repo_row.addWidget(self.repo_input, 1)
            repo_row.addWidget(self.repo_button)
            self._root.addLayout(repo_row)

            self._root.addStretch(1)
            self.refresh()

        # ---- catalog rows ----

        def refresh(self):
            while self.list_layout.count():
                item = self.list_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()
            self.rows = {}
            self._entries = {}
            from qfluentwidgets import CaptionLabel, StrongBodyLabel
            cfg = self.win.cfg
            for entry in mm.search(self.search.text()):
                self._entries[entry["id"]] = entry
                self.rows[entry["id"]] = self._make_row(entry, cfg)

        def _make_row(self, entry, cfg):
            from qfluentwidgets import CaptionLabel, StrongBodyLabel
            container = QtWidgets.QWidget()
            lay = QtWidgets.QVBoxLayout(container)
            lay.setContentsMargins(8, 6, 8, 6)
            lay.setSpacing(2)

            top = QtWidgets.QHBoxLayout()
            title = StrongBodyLabel(entry["repo"].split("/")[-1])
            title.setObjectName("ModelTitle")
            size = CaptionLabel(_fmt_size(entry.get("size_bytes")))
            top.addWidget(title)
            top.addStretch(1)
            top.addWidget(size)
            lay.addLayout(top)

            desc = CaptionLabel(entry.get("description") or entry["repo"])
            desc.setWordWrap(True)
            lay.addWidget(desc)

            bottom = QtWidgets.QHBoxLayout()
            status = CaptionLabel()
            status.setObjectName("ModelStatus")
            bar = QtWidgets.QProgressBar()
            bar.setFixedWidth(220)
            bar.setVisible(False)
            install_btn = PushButton("安裝")
            delete_btn = PushButton("刪除")
            delete_btn.setObjectName("DeleteButton")
            install_btn.clicked.connect(
                lambda: self._on_install_btn(entry["id"]))
            delete_btn.clicked.connect(
                lambda: self._delete(entry["id"]))
            bottom.addWidget(status)
            bottom.addStretch(1)
            bottom.addWidget(bar)
            bottom.addWidget(install_btn)
            bottom.addWidget(delete_btn)
            lay.addLayout(bottom)

            installed = installed_entry(cfg, entry["id"])
            if installed is not None:
                status.setText("已安裝")
                status.setStyleSheet("color: #16a34a;")
                install_btn.setVisible(False)
            else:
                status.setText("未安裝")
                status.setStyleSheet("color: #7a7a7a;")
                delete_btn.setVisible(False)
            self.list_layout.addWidget(container)
            return {"container": container, "bar": bar, "status": status,
                    "install_btn": install_btn, "delete_btn": delete_btn}

        # ---- install ----

        def _spec(self, entry):
            return {k: entry.get(k) for k in (
                "id", "engine", "repo", "convert", "languages", "size_bytes")}

        def _install_entry(self, entry, synthetic=False):
            if self.installing:
                InfoBar.info("仲有下載進行緊", "等佢完咗先開另一個。",
                             parent=self, position=InfoBarPosition.TOP, duration=3000)
                return
            if (is_installed(self.win.cfg, entry["id"]) and
                    os.path.isdir(entry.get("source_dir") or "")):
                InfoBar.warning("已經裝咗", "「%s」喺度喇, 唔使再裝。"
                                % entry["repo"], parent=self,
                                position=InfoBarPosition.TOP, duration=3000)
                return
            worker = _ModelInstall(self.win.cfg, self._spec(entry),
                                   self._backend)
            self.installing[entry["id"]] = worker
            if synthetic:
                row = self._make_row(entry, self.win.cfg)
                self.rows[entry["id"]] = row
                self._entries[entry["id"]] = entry
                self.list_layout.insertWidget(0, row["container"])
            self._set_row_state(entry["id"], True)
            worker.signals.progress.connect(
                lambda done, total, status, rid=entry["id"]:
                self._on_progress(rid, done, total, status))
            worker.signals.done.connect(self._on_install_done)
            worker.signals.error.connect(self._on_install_error)
            worker.signals.cancelled.connect(self._on_install_cancelled)
            worker.start()

        def _on_install_btn(self, entry_id):
            worker = self.installing.get(entry_id)
            if worker is not None:
                worker.request_cancel()
                return
            entry = self._entries.get(entry_id)
            if entry is not None:
                self._install_entry(entry)

        def _set_row_state(self, entry_id, installing):
            row = self.rows.get(entry_id)
            if row is None:
                return
            row["install_btn"].setText("取消" if installing else "安裝")
            row["install_btn"].setEnabled(True)
            row["bar"].setVisible(installing)
            if not installing:
                row["bar"].setRange(0, 1)
                row["bar"].setValue(0)

        def _on_progress(self, entry_id, done, total, status):
            row = self.rows.get(entry_id)
            if row is None:
                return
            if status == "converting":
                row["bar"].setRange(0, 0)
                row["bar"].setValue(0)
                row["bar"].setFormat("轉換緊…")
            else:
                total = max(total, 1)
                row["bar"].setRange(0, total)
                row["bar"].setValue(done)
                pct = int(100 * done / total)
                row["bar"].setFormat("%p%")
                row["status"].setText(self._PROGRESS_LABEL.get(
                    status, "下載緊… {pct}%").format(pct=pct))
                row["status"].setStyleSheet("color: #0078d4;")

        def _on_install_done(self, cfg):
            self.win.apply_cfg(cfg)
            self.installing.clear()
            self.refresh()
            InfoBar.success("安裝完成", "去「模型」嗰頁就可以揀。",
                            parent=self, position=InfoBarPosition.TOP)

        def _on_install_error(self, msg):
            self.installing.clear()
            self.refresh()
            InfoBar.error("安裝失敗", msg, parent=self,
                          position=InfoBarPosition.TOP)

        def _on_install_cancelled(self):
            self.installing.clear()
            self.refresh()
            InfoBar.info("已取消下載", "", parent=self,
                         position=InfoBarPosition.TOP)

        def _install_custom(self):
            repo = self.repo_input.text().strip()
            if not repo:
                return
            try:
                spec = mm.spec_from_repo(repo)
            except RuntimeError as e:
                InfoBar.error("安裝失敗", str(e), parent=self,
                              position=InfoBarPosition.TOP)
                return
            entry = dict(spec)
            entry["source_dir"] = ""
            entry["description"] = spec["repo"]
            self._install_entry(entry, synthetic=True)

        # ---- delete ----

        def _delete(self, entry_id):
            cfg = self.win.cfg
            reason = mm.can_uninstall(cfg, entry_id)
            if reason:
                InfoBar.warning("刪唔到", reason, parent=self,
                                position=InfoBarPosition.TOP)
                return
            entry = installed_entry(cfg, entry_id)
            size = (entry or {}).get("size_bytes") or 0
            if size > 500_000_000:
                gb = size / 1e9
                ans = QtWidgets.QMessageBox.question(
                    self, "確認刪除",
                    "「%s」約 %.1f GB, 刪咗要重新下載先有用。真係刪？"
                    % (entry_id, gb))
                if ans != QtWidgets.QMessageBox.StandardButton.Yes:
                    return
            try:
                new_cfg = mm.uninstall(cfg, entry_id)
            except RuntimeError as e:
                InfoBar.error("刪除失敗", str(e), parent=self,
                              position=InfoBarPosition.TOP)
                return
            self.win.apply_cfg(new_cfg)
            self.refresh()
            InfoBar.success("已刪除", "「%s」移除咗。"
                            % entry_id, parent=self,
                            position=InfoBarPosition.TOP)

    class LogViewerWindow(QtWidgets.QWidget):
        """Read-only live tail of the debug log (app.log).

        Loads the whole history on open, then a QTimer polls the file and
        appends new lines. Auto-scrolls to the newest line unless the user
        scrolls up (a 跟到尾 checkbox tracks that). Has a Copy button.
        """

        POLL_MS = 500

        def __init__(self, log_path, parent=None):
            super().__init__(parent)
            self.setWindowTitle("WhisperTrad Debug Log")
            self.resize(760, 480)
            self._tailer = LogTailer(log_path)
            self._follow = True

            self.text = QtWidgets.QPlainTextEdit(self)
            self.text.setReadOnly(True)
            self.text.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)

            self.copy_button = QtWidgets.QPushButton("Copy", self)
            self.copy_button.clicked.connect(self.text.copy)

            self.follow_check = QtWidgets.QCheckBox("跟到尾", self)
            self.follow_check.setChecked(True)
            self.follow_check.toggled.connect(self._set_follow)
            self.text.verticalScrollBar().valueChanged.connect(self._on_scrolled)

            row = QtWidgets.QHBoxLayout()
            row.addWidget(self.follow_check)
            row.addStretch(1)
            row.addWidget(self.copy_button)

            lay = QtWidgets.QVBoxLayout(self)
            lay.addLayout(row)
            lay.addWidget(self.text, 1)

            self._timer = QtCore.QTimer(self)
            self._timer.timeout.connect(self._refresh)
            self._timer.start(self.POLL_MS)
            self._refresh()

        def _set_follow(self, checked):
            self._follow = checked

        def _on_scrolled(self, value):
            # user scrolled up -> stop forcing the tail; scrolling back to the
            # bottom re-enables it (matching the checkbox).
            sb = self.text.verticalScrollBar()
            at_bottom = value >= sb.maximum() - 1
            if at_bottom:
                self.follow_check.setChecked(True)
            else:
                self._follow = False
                self.follow_check.setChecked(False)

        def _refresh(self):
            new = self._tailer.read_new()
            if not new:
                return
            sb = self.text.verticalScrollBar()
            at_bottom = sb.value() >= sb.maximum() - 1
            self.text.appendPlainText(new.rstrip("\n"))
            if self._follow or (at_bottom and self.follow_check.isChecked()):
                sb.setValue(sb.maximum())


def _fmt_size(n):
    if not n:
        return ""
    if n >= 1e9:
        return "%.1f GB" % (n / 1e9)
    if n >= 1e6:
        return "%.0f MB" % (n / 1e6)
    return "%.0f KB" % (n / 1e3)


class LogTailer:
    """Incrementally reads a growing log file from its last-read offset.

    Each ``read_new()`` returns only the bytes appended since the previous
    call, so the viewer can replay the whole file on open (offset 0) and then
    live-tail. Missing files return ""; a file rewritten shorter than the last
    offset is treated as a fresh file.
    """

    def __init__(self, path):
        self._path = path
        self._pos = 0

    def read_new(self):
        try:
            size = os.path.getsize(self._path)
        except OSError:
            self._pos = 0
            return ""
        if size < self._pos:
            self._pos = 0  # rewritten/truncated -> re-read from the top
        try:
            with open(self._path, "r", encoding="utf-8", errors="replace") as f:
                f.seek(self._pos)
                text = f.read()
                self._pos = f.tell()
                return text
        except OSError:
            self._pos = 0
            return ""


_open_windows = []  # Python refs: GC of the wrapper would destroy the widget


def serve(req_queue, ready):
    """Boot the process-wide settings GUI on the calling thread.

    Called from the dedicated GUI thread. The qfluentwidgets import happened on
    this same thread (see module import + whispertrad's boot thread), so its
    module-level QObjects and the QApplication share one thread — mixing them
    across threads hard-crashes on open. Runs the event loop until the process
    ends, serving window-open requests from ``req_queue`` (each a tagged tuple
    ``("settings", cfg_path, on_close)`` or ``("log", log_path, on_close)``)
    and setting ``ready`` once the app exists.
    """
    if not _HAS_GUI:
        print("PySide6 + PyQt-Fluent-Widgets required: "
              "pip install PySide6-Fluent-Widgets")
        return
    from PySide6 import QtCore, QtWidgets
    app = QtWidgets.QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    poll = QtCore.QTimer()
    poll.timeout.connect(lambda: _drain_reqs(req_queue))
    poll.start(50)
    ready.set()
    app.exec()


def _drain_reqs(req_queue):
    """Pop window requests onto the GUI thread (called from its event loop)."""
    while True:
        try:
            tag, arg, on_close = req_queue.get_nowait()
        except queue.Empty:
            return
        if tag == "log":
            win = LogViewerWindow(arg)
        else:
            win = SettingsWindow(arg)
        win.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        win.destroyed.connect(lambda: _window_closed(win, on_close))
        _open_windows.append(win)
        win.show()


def _window_closed(win, on_close):
    if win in _open_windows:
        _open_windows.remove(win)
    if on_close is not None:
        on_close()



def main(argv=None, cfg_path=None):
    if not _HAS_GUI:
        print("PySide6 + PyQt-Fluent-Widgets required: "
              "pip install PySide6-Fluent-Widgets")
        return 1
    from PySide6 import QtWidgets
    app = QtWidgets.QApplication(sys.argv if argv is None else argv)
    cfg_path = cfg_path or (sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PATH)
    win = SettingsWindow(cfg_path)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
