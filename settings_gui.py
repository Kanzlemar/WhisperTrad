# WhisperTrad Settings GUI (PySide6).
# Reads and writes the shared settings file next to the app via the settings
# module, so the running main app picks changes up by cold-read. Not imported
# by the main app (which avoids the PySide6 dependency); run standalone, e.g.
#   python settings_gui.py [path-to-settings.json]
import os
import sys

from settings import (
    DEFAULT_PRESET,
    DEFAULTS,
    LANGUAGES,
    PRESET_LABELS,
    PRESET_OPTIONS,
    VALID_MODEL_DEVICES,
    get_settings,
    save_settings,
)

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json")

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
            parts = []
            if self._combo["ctrl"]:
                parts.append("Ctrl")
            if self._combo["alt"]:
                parts.append("Alt")
            if self._combo["shift"]:
                parts.append("Shift")
            if self._combo["win"]:
                parts.append("Win")
            base = QKeySequence(self._combo["vk"]).toString()
            parts.append(base if base else "?")
            self.setText(" + ".join(parts) if self._combo["vk"] else "Click and press combo")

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
            try:
                import sounddevice as sd
                devs = sd.query_devices()
                names = [d["name"] for d in devs if d["max_input_channels"] > 0]
                return ["default"] + names
            except Exception:
                return ["default"]

        def _build(self):
            from PySide6.QtWidgets import (
                QCheckBox, QComboBox, QFormLayout, QGroupBox, QLabel,
                QLineEdit, QPushButton, QVBoxLayout, QWidget,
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
            root.addWidget(group)

            # Model
            group = QGroupBox("Model")
            form = QFormLayout(group)
            self.model = QComboBox()
            for preset_id in PRESET_OPTIONS:
                self.model.addItem(PRESET_LABELS[preset_id], preset_id)
            current_preset = self.cfg["model"].get("preset", DEFAULT_PRESET)
            if current_preset in PRESET_OPTIONS:
                self.model.setCurrentIndex(PRESET_OPTIONS.index(current_preset))
            elif current_preset == "auto":
                self.model.addItem("Auto (legacy)", "auto")
                self.model.setCurrentIndex(self.model.count() - 1)
            form.addRow("Model", self.model)
            self.compute = QComboBox()
            self.compute.addItems(list(VALID_MODEL_DEVICES))
            self.compute.setCurrentText(self.cfg["model"]["device"])
            form.addRow("Compute", self.compute)
            root.addWidget(group)

            # Converter
            group = QGroupBox("Converter (restart to apply)")
            form = QFormLayout(group)
            self.python = QLineEdit(self.cfg["converter"]["python_exe"])
            form.addRow("Python exe", self.python)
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
            cfg["model"]["preset"] = self.model.itemData(self.model.currentIndex())
            cfg["model"]["device"] = self.compute.currentText()
            cfg["converter"]["python_exe"] = self.python.text()
            save_settings(self.cfg_path, cfg)
            self.note.setText("Saved. Model change applies from your next dictation; converter change needs a restart.")
            self.note.setStyleSheet("color: green;")


def main(argv=None):
    if not _HAS_PYSIDE:
        print("PySide6 is required: pip install PySide6")
        return 1
    app = QtWidgets.QApplication(sys.argv if argv is None else argv)
    cfg_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PATH
    win = SettingsWindow(cfg_path)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())