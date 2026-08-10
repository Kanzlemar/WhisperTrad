# WhisperTrad Settings GUI (PySide6).
# Reads and writes the shared settings file next to the app via the settings
# module, so the running main app picks changes up by cold-read. Not imported
# by the main app (which avoids the PySide6 dependency); run standalone, e.g.
#   python settings_gui.py [path-to-settings.json]
import os
import sys

import audio_io
import paths

from settings import (
    DEFAULT_PRESET,
    DEFAULTS,
    LANGUAGES,
    VALID_MODEL_DEVICES,
    bundled_preset_options,
    get_settings,
    preset_label,
    save_settings,
)

DEFAULT_PATH = paths.settings_file()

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
# Passing a raw VK straight to QKeySequence misreads it as a Qt/ASCII key
# (e.g. VK_LWIN 0x5B renders as the left bracket '[').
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

try:
    from PySide6 import QtWidgets, QtCore, QtGui  # noqa: F401
    _HAS_PYSIDE = True
except Exception:  # pragma: no cover - environment without PySide6
    _HAS_PYSIDE = False
    QtWidgets = QtCore = QtGui = None

if _HAS_PYSIDE:
    class HotkeyCapture(QtWidgets.QPushButton):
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
                self.setText("Click and press combo")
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
            self.setText("Press new combo...")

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

    class SettingsWindow(QtWidgets.QMainWindow):
        def __init__(self, cfg_path):
            super().__init__()
            self.cfg_path = cfg_path
            self.cfg = get_settings(cfg_path)
            self.setWindowTitle("WhisperTrad Settings")
            self.resize(480, 560)
            self._build()

        def _device_names(self):
            names = [d["name"] for d in audio_io.list_input_devices()]
            return ["default"] + names

        def _build(self):
            from PySide6.QtWidgets import (
                QCheckBox, QComboBox, QFormLayout, QGroupBox, QLabel,
                QPushButton, QVBoxLayout, QWidget,
            )
            central = QWidget()
            root = QVBoxLayout(central)

            # Recording
            group = QGroupBox("Recording")
            form = QFormLayout(group)
            self.rec_device = QComboBox()
            self.rec_device.addItems(self._device_names())
            wanted = self.cfg["recording"]["device"]
            idx = 0 if wanted in ("default", "") else self.rec_device.findText(wanted)
            self.rec_device.setCurrentIndex(idx if idx >= 0 else 0)
            form.addRow("Device", self.rec_device)
            root.addWidget(group)

            # Hotkey
            group = QGroupBox("Hotkey")
            hbox = QVBoxLayout(group)
            self.hotkey = HotkeyCapture()
            self.hotkey.set_combo(self.cfg["hotkey"])
            hbox.addWidget(self.hotkey)
            root.addWidget(group)

            # Language
            group = QGroupBox("Language")
            form = QFormLayout(group)
            self.language = QComboBox()
            self.language.addItems(list(LANGUAGES))
            self.language.setCurrentText(self.cfg["language"])
            form.addRow("Language", self.language)
            self.trad = QCheckBox("Convert Simplified -> Traditional Hong Kong")
            self.trad.setChecked(self.cfg["convert_to_traditional"])
            form.addRow("", self.trad)
            self.output = QComboBox()
            self.output.addItem("Paste (Ctrl+V)", "paste")
            self.output.addItem("Type (per-char)", "type")
            self.output.setCurrentIndex(
                0 if self.cfg.get("delivery_mode", "paste") == "paste" else 1)
            form.addRow("Output", self.output)
            root.addWidget(group)

            # Model
            group = QGroupBox("Model")
            form = QFormLayout(group)
            self.model = QComboBox()
            opts = bundled_preset_options()
            for preset_id in opts:
                self.model.addItem(preset_label(preset_id), preset_id)
            current_preset = self.cfg["model"].get("preset", DEFAULT_PRESET)
            if current_preset in opts:
                self.model.setCurrentIndex(opts.index(current_preset))
            elif current_preset == "auto":
                self.model.addItem("Auto (legacy)", "auto")
                self.model.setCurrentIndex(self.model.count() - 1)
            form.addRow("Model", self.model)
            self.compute = QComboBox()
            self.compute.addItems(list(VALID_MODEL_DEVICES))
            self.compute.setCurrentText(self.cfg["model"]["device"])
            form.addRow("Compute", self.compute)
            root.addWidget(group)

            # Save / note
            self.note = QLabel("")
            self.note.setWordWrap(True)
            root.addWidget(self.note)
            save = QPushButton("Save")
            save.clicked.connect(self.save)
            root.addWidget(save)
            self.setCentralWidget(central)

        def save(self):
            cfg = get_settings(self.cfg_path)  # reload, preserve unknown keys
            cfg["recording"]["device"] = self.rec_device.currentText()
            cfg["hotkey"] = self.hotkey.combo()
            cfg["language"] = self.language.currentText()
            cfg["convert_to_traditional"] = self.trad.isChecked()
            cfg["delivery_mode"] = self.output.currentData()
            cfg["model"]["preset"] = self.model.itemData(self.model.currentIndex())
            cfg["model"]["device"] = self.compute.currentText()
            save_settings(self.cfg_path, cfg)
            self.note.setText("Saved. Model change applies from your next dictation.")
            self.note.setStyleSheet("color: green;")


def main(argv=None, cfg_path=None):
    if not _HAS_PYSIDE:
        print("PySide6 is required: pip install PySide6")
        return 1
    app = QtWidgets.QApplication(sys.argv if argv is None else argv)
    cfg_path = cfg_path or (sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PATH)
    win = SettingsWindow(cfg_path)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())