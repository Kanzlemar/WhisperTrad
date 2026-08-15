# WhisperTrad Settings GUI (PySide6 + PyQt-Fluent-Widgets).
# Reads and writes the shared settings file next to the app via the settings
# module, so the running main app picks changes up by cold-read. Not imported
# by the main app (which avoids the PySide6 dependency); run standalone, e.g.
#   python settings_gui.py [path-to-settings.json]
import os
import queue
import sys
import threading

import audio_io
import autostart
import model_hub
import model_manager as mm

from settings import (
    DEFAULT_PRESET,
    DEFAULTS,
    LANGUAGES,
    VALID_MODEL_DEVICES,
    VALID_UI_THEMES,
    backend_label,
    get_settings,
    installed_entry,
    is_installed,
    preset_label,
    preset_options_for,
    save_settings,
    start_at_login,
    ui_accent,
    ui_theme,
)

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "settings.json")


def _autostart_applied(cfg):
    """The Run key's actual state; falls back to the persisted intent."""
    try:
        return autostart.is_enabled()
    except Exception:
        return start_at_login(cfg)

# Qt.Key -> Windows virtual-key code for keys where the numeric values differ.
_QT_KEY_TO_VK = {
    0x01000003: 0x0D,  # Key_Return
    0x01000004: 0x1B,  # Key_Escape
    0x01000005: 0x08,  # Key_Backspace
    0x01000006: 0x09,  # Key_Tab
    0x01000020: 0x20,  # Key_Space
    0x01000030: 0x70, 0x01000031: 0x71, 0x01000032: 0x72, 0x01000033: 0x73,
    0x01000034: 0x74, 0x01000035: 0x75, 0x01000036: 0x76, 0x01000037: 0x77,
    0x01000038: 0x78, 0x01000039: 0x79, 0x0100003A: 0x7A, 0x0100003B: 0x7B,
    0x0100003C: 0x7C, 0x0100003D: 0x7D, 0x0100003E: 0x7E, 0x0100003F: 0x7F,
    0x01000040: 0x80, 0x01000041: 0x81, 0x01000042: 0x82, 0x01000043: 0x83,
    0x01000044: 0x84, 0x01000045: 0x85, 0x01000046: 0x86, 0x01000047: 0x87,
}  # F1..F24

# Windows VK -> Qt::Key code: the inverse of _QT_KEY_TO_VK plus the modifier
# keys. Used to render a stored VK back into a human name via QKeySequence.
_VK_TO_QT_KEY = {vk: qt for qt, vk in _QT_KEY_TO_VK.items()}
_VK_TO_QT_KEY.update({
    0x10: 0x01000020,  # VK_SHIFT   -> Qt.Key_Shift
    0x11: 0x01000011,  # VK_CONTROL -> Qt.Key_Control
    0x12: 0x01000017,  # VK_MENU    -> Qt.Key_Alt
    0x5B: 0x01000006,  # VK_LWIN    -> Qt.Key_Meta
    0x5C: 0x01000006,  # VK_RWIN    -> Qt.Key_Meta
})

# Modifier VK codes whose flag name can serve as the display label.
_VK_MODIFIER_FLAG = {
    0x10: "shift",
    0x11: "ctrl",
    0x12: "alt",
    0x5B: "win",
    0x5C: "win",
}

_HOTKEY_FLAG_LABELS = {
    "ctrl": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "win": "Win",
}


def _have_gui():
    """True when PySide6 + qfluentwidgets are importable without error."""
    try:
        import PySide6  # noqa: F401
        import qfluentwidgets  # noqa: F401
        return True
    except Exception:
        return False


_HAS_GUI = _have_gui()


if _HAS_GUI:
    from PySide6 import QtCore, QtGui, QtWidgets  # noqa: F401
    from qfluentwidgets import (
        ColorPickerButton,
        ComboBox,
        FluentIcon,
        FluentWindow,
        InfoBar,
        InfoBarPosition,
        NavigationItemPosition,
        PrimaryPushButton,
        PushButton,
        SwitchButton,
        StrongBodyLabel,
        Theme,
        setTheme,
        setThemeColor,
    )

    class HotkeyCapture(PrimaryPushButton):
        """A capture-style field: click, then press the new key combo."""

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

        def combo(self):
            return dict(self._combo)

        def _render(self):
            from PySide6.QtGui import QKeySequence
            vk = self._combo["vk"]
            if not vk:
                self.setText("㩒入新組合...")
                return
            parts = [label for flag, label in _HOTKEY_FLAG_LABELS.items()
                     if self._combo[flag]]
            base_flag = _VK_MODIFIER_FLAG.get(vk)
            if base_flag and self._combo[base_flag]:
                pass  # the base key is that same modifier, already listed above
            else:
                name = QKeySequence(_VK_TO_QT_KEY.get(vk, vk)).toString()
                parts.append(name if name else "?")
            self.setText(" + ".join(parts))

        def _start(self):
            self._capturing = True
            self._mod_keys = []     # distinct modifier keys pressed (in order)
            self._down = set()      # which modifier keys are currently held
            self.setText("㩒新組合...")

        def _modifier_vk(self, key):
            from PySide6.QtCore import Qt
            return {
                int(Qt.Key_Control): (0x11, "ctrl"),
                int(Qt.Key_Alt): (0x12, "alt"),
                int(Qt.Key_Shift): (0x10, "shift"),
                int(Qt.Key_Meta): (0x5B, "win"),   # VK_LWIN
            }.get(key)

        def _finish(self, combo):
            self._combo = combo
            self._capturing = False
            self._mod_keys = []
            self._down = set()
            self.setChecked(False)
            self.setFocus()
            self._render()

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
                "vk": _QT_KEY_TO_VK.get(key, key),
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
            label = QtWidgets.QLabel(label_text)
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

            self.save_button = PrimaryPushButton("儲存")
            self.save_button.clicked.connect(win.save)
            self._root.addWidget(self.save_button)
            self._root.addStretch(1)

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
            self._root.addStretch(1)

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
            self._root.addStretch(1)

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
            self._root.addStretch(1)

    class _ModelPage(_Page):
        def __init__(self, win):
            super().__init__("模型", win)
            self.model = ComboBox()
            opts = preset_options_for(win.cfg)
            for preset_id in opts:
                self.model.addItem(preset_label(preset_id, win.cfg),
                                   userData=preset_id)
            current_preset = win.cfg["model"].get("preset", DEFAULT_PRESET)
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

            self.status_label = StrongBodyLabel(backend_label(win.cfg))
            from qfluentwidgets import BodyLabel, CaptionLabel
            self._root.addWidget(BodyLabel("而家嘅模型"))
            self._root.addWidget(self.status_label)
            self._root.addWidget(CaptionLabel("模型改動下次聽寫起生效"))
            self._root.addStretch(1)

    class _AppearancePage(_Page):
        def __init__(self, win):
            super().__init__("外觀", win)
            self.theme = ComboBox()
            self.theme.addItems(list(VALID_UI_THEMES))
            self.theme.setCurrentText(ui_theme(win.cfg))
            self.add_row("主題", self.theme, row=0,
                         hint="system = 跟 Windows 主題")

            self.accent_button = ColorPickerButton(
                QtGui.QColor(ui_accent(win.cfg)), "強調色")
            self.add_row("", self.accent_button, row=1,
                         hint="揀一個 accent 色")
            self._root.addWidget(self._card)
            self._root.addStretch(1)

    class SettingsWindow(FluentWindow):
        """Fluent sidebar settings window, six pages, Cantonese labels."""

        def __init__(self, cfg_path):
            super().__init__()
            self.cfg_path = cfg_path
            cfg = get_settings(cfg_path)
            adopted = mm.adopt_builtins(cfg)
            if adopted["model"]["installed"] != cfg["model"]["installed"]:
                save_settings(cfg_path, adopted)
            self.cfg = adopted
            self._apply_theme_policy()
            self.setWindowTitle("WhisperTrad 設定")
            self.resize(760, 560)
            self._build()

        def _apply_theme_policy(self):
            """Apply the persisted theme + accent before any page appears."""
            if ui_theme(self.cfg) == "light":
                setTheme(Theme.LIGHT)
            elif ui_theme(self.cfg) == "dark":
                setTheme(Theme.DARK)
            setThemeColor(ui_accent(self.cfg))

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
            self.general_page = _GeneralPage(self)
            self.recording_page = _RecordingPage(self)
            self.hotkey_page = _HotkeyPage(self)
            self.language_page = _LanguagePage(self)
            self.model_page = _ModelPage(self)
            self.models_page = _ModelManagerPage(self)
            self.appearance_page = _AppearancePage(self)

            self.addSubInterface(self.general_page, FluentIcon.HOME, "一般")
            self.addSubInterface(self.recording_page, FluentIcon.MICROPHONE, "錄音")
            self.addSubInterface(self.hotkey_page, FluentIcon.SETTING, "熱鍵")
            self.addSubInterface(self.language_page, FluentIcon.LANGUAGE, "語言")
            self.addSubInterface(self.model_page, FluentIcon.ROBOT, "模型")
            self.addSubInterface(self.models_page, FluentIcon.DOWNLOAD, "模型管理")
            self.addSubInterface(self.appearance_page, FluentIcon.PALETTE, "外觀",
                                 position=NavigationItemPosition.BOTTOM)

        def apply_cfg(self, cfg):
            """Persist a cfg mutated by a background worker (model installs)."""
            save_settings(self.cfg_path, cfg)
            self.cfg = cfg

        def save(self):
            cfg = get_settings(self.cfg_path)  # reload, preserve unknown keys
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
            save_settings(self.cfg_path, cfg)
            self.cfg = cfg
            self._apply_theme_policy()
            try:
                autostart.apply_intent(enabled=cfg["general"]["start_at_login"])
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

        Pulls its device/sample-rate knowledge from the audio backend, drives a
        QProgressBar from captured RMS, then plays the take back through the
        system default output. Injectable hook points keep the logic testable
        without a sound card.
        """

        DURATION = 3.0

        def __init__(self, device, meter=None, parent=None, sleep=None,
                     open_stream=None, play=None, signals=None):
            self.device = device
            self.meter = meter
            self._sleep = sleep
            self._open_stream = open_stream or self._default_open_stream
            self._play = play or self._default_play
            self.signals = signals or _MicSignals()
            if meter is not None:
                self.signals.meter.connect(meter.setValue)

        @staticmethod
        def _default_open_stream(device, samplerate):
            import sounddevice as sd
            from audio_io import resolve_device
            idx = resolve_device(device)  # None = system default
            return sd.InputStream(device=idx, samplerate=samplerate,
                                  channels=1, dtype="float32")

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
            from audio_io import Resampler, resolve_device
            device = None if self.device in ("default", "") else self.device
            chans = []
            rate = 16000
            resampler = None
            stream = None
            try:
                try:
                    stream = self._open_stream(device, rate)
                except Exception:
                    # WASAPI passes through only the native rate, so a 16 kHz
                    # request is rejected; reopen at the device's native rate
                    # and resample down in-process (mirrors Recorder.start).
                    idx = resolve_device(device)
                    if idx is None:
                        raise
                    import sounddevice as sd
                    native = int(sd.query_devices()[idx]["default_samplerate"])
                    stream = self._open_stream(device, native)
                    resampler = Resampler(native, rate)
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