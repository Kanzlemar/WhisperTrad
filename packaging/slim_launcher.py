"""Slim WhisperTrad launcher.

Fast path: when ``runtime/runtime-ready.json`` matches the shipped
requirements fingerprint, spawn the venv app and exit immediately without
importing PySide6. Otherwise show a small dark-themed bootstrap window that
runs the four-step ``uv`` install and launches the app on success.
"""
import ctypes
import os
import sys
import threading
import time

try:
    import slim_runtime
except ImportError:  # direct script execution / frozen bundle
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import slim_runtime

APP_USER_MODEL_ID = "WhisperTrad.App"
WINDOW_TITLE = "WhisperTrad 首次執行環境安裝"
DESCRIPTION_TEXT = (
    "將從官方 PyTorch / PyPI CDN 下載並安裝獨立 Python 3.10 + "
    "AI 語音組件（約 3–4 GB），完成後會自動啟動 WhisperTrad 並打開"
    "「新手導覽」下載模型；毋須預裝 Python。"
)
MIN_FREE_GB = 8.0


def exe_dir():
    """Folder holding WhisperTrad.exe (frozen) or the repo root (dev)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _set_app_user_model_id():
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            APP_USER_MODEL_ID)
    except Exception:
        pass


def _icon_path(paths):
    candidates = [
        os.path.join(paths.app_dir, "assets", "whispertrad.ico"),
    ]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "assets", "whispertrad.ico"))
    candidates.append(os.path.join(exe_dir(), "assets", "whispertrad.ico"))
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


_STYLESHEET = """
QWidget {
    background-color: #0F1419;
    color: #E6EDF3;
    font-family: "Segoe UI", "Microsoft JhengHei UI", sans-serif;
    font-size: 13px;
}
QLabel#title {
    color: #FFFFFF;
    font-size: 20px;
    font-weight: 700;
}
QLabel#desc {
    color: #B7C4CF;
    font-size: 13px;
}
QLabel#stage {
    color: #22D2FF;
    font-size: 14px;
    font-weight: 600;
}
QProgressBar {
    border: 1px solid #26323D;
    border-radius: 6px;
    background-color: #161D24;
    color: #E6EDF3;
    text-align: center;
    height: 22px;
}
QProgressBar::chunk {
    background-color: #22D2FF;
    border-radius: 5px;
}
QPlainTextEdit {
    background-color: #0B1015;
    border: 1px solid #26323D;
    border-radius: 8px;
    color: #C9D6E0;
    padding: 8px;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12px;
}
QPushButton {
    background-color: #1B242D;
    border: 1px solid #2C3A46;
    border-radius: 8px;
    color: #E6EDF3;
    padding: 9px 18px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #23303B;
    border-color: #3A4C5C;
}
QPushButton:disabled {
    background-color: #151C23;
    border-color: #202A33;
    color: #6B7A88;
}
QPushButton#primary {
    background-color: #22D2FF;
    border: 1px solid #22D2FF;
    color: #061018;
}
QPushButton#primary:hover {
    background-color: #5BE0FF;
    border-color: #5BE0FF;
}
QPushButton#primary:disabled {
    background-color: #17414D;
    border-color: #17414D;
    color: #7F9BA5;
}
"""


def _run_bootstrap(paths, argv=None):
    from PySide6 import QtCore, QtGui, QtWidgets

    class BootstrapWindow(QtWidgets.QWidget):
        stage_changed = QtCore.Signal(int, int, str)
        log_received = QtCore.Signal(str)
        install_finished = QtCore.Signal(bool, str)

        def __init__(self, runtime_paths):
            super().__init__()
            self._paths = runtime_paths
            self._cancel_event = None
            self._worker = None
            self._installing = False
            self._closing = False
            self._close_pending = False
            self._disk_ok, self._disk_free_gb = slim_runtime.disk_space_check(
                runtime_paths.exe_dir, min_gb=MIN_FREE_GB)
            self._build_ui()
            self.stage_changed.connect(self._on_stage)
            self.log_received.connect(self._on_log)
            self.install_finished.connect(self._on_install_finished)
            self._update_disk_label()

        def _build_ui(self):
            self.setWindowTitle(WINDOW_TITLE)
            self.setMinimumSize(620, 520)
            self.resize(700, 580)
            self.setStyleSheet(_STYLESHEET)

            root = QtWidgets.QVBoxLayout(self)
            root.setContentsMargins(24, 24, 24, 20)
            root.setSpacing(12)

            icon_path = _icon_path(self._paths)
            icon = QtGui.QIcon(icon_path) if icon_path else QtGui.QIcon()
            if not icon.isNull():
                self.setWindowIcon(icon)

            header = QtWidgets.QHBoxLayout()
            header.setSpacing(14)
            if not icon.isNull():
                icon_label = QtWidgets.QLabel()
                icon_label.setPixmap(
                    icon.pixmap(48, 48))
                icon_label.setFixedSize(48, 48)
                header.addWidget(icon_label, 0, QtCore.Qt.AlignTop)

            titles = QtWidgets.QVBoxLayout()
            titles.setSpacing(4)
            title = QtWidgets.QLabel(WINDOW_TITLE)
            title.setObjectName("title")
            title.setWordWrap(True)
            titles.addWidget(title)
            desc = QtWidgets.QLabel(DESCRIPTION_TEXT)
            desc.setObjectName("desc")
            desc.setWordWrap(True)
            titles.addWidget(desc)
            header.addLayout(titles, 1)
            root.addLayout(header)

            self.disk_label = QtWidgets.QLabel()
            self.disk_label.setObjectName("disk")
            self.disk_label.setWordWrap(True)
            root.addWidget(self.disk_label)

            self.stage_label = QtWidgets.QLabel(
                "準備就緒。按「開始安裝環境」後，安裝期間請保持網絡連線。")
            self.stage_label.setObjectName("stage")
            self.stage_label.setWordWrap(True)
            root.addWidget(self.stage_label)

            self.progress = QtWidgets.QProgressBar()
            self.progress.setRange(0, 4)
            self.progress.setValue(0)
            self.progress.setFormat("%v / %m")
            root.addWidget(self.progress)

            self.log_box = QtWidgets.QPlainTextEdit()
            self.log_box.setReadOnly(True)
            self.log_box.setLineWrapMode(QtWidgets.QPlainTextEdit.NoWrap)
            self.log_box.setMaximumBlockCount(5000)
            self.log_box.setPlaceholderText("安裝日誌會顯示在這裡…")
            self.log_box.setMinimumHeight(220)
            root.addWidget(self.log_box, 1)

            buttons = QtWidgets.QHBoxLayout()
            buttons.setSpacing(10)
            buttons.addStretch(1)
            self.start_btn = QtWidgets.QPushButton("開始安裝環境")
            self.start_btn.setObjectName("primary")
            self.start_btn.setCursor(QtCore.Qt.PointingHandCursor)
            self.cancel_btn = QtWidgets.QPushButton("取消")
            self.cancel_btn.setCursor(QtCore.Qt.PointingHandCursor)
            self.cancel_btn.setEnabled(False)
            self.close_btn = QtWidgets.QPushButton("關閉")
            self.close_btn.setCursor(QtCore.Qt.PointingHandCursor)
            buttons.addWidget(self.start_btn)
            buttons.addWidget(self.cancel_btn)
            buttons.addWidget(self.close_btn)
            root.addLayout(buttons)

            self.start_btn.clicked.connect(self._start_install)
            self.cancel_btn.clicked.connect(self._cancel_install)
            self.close_btn.clicked.connect(self.close)

        def _update_disk_label(self):
            if self._disk_ok:
                text = "磁碟空間：剩餘 %.1f GB（需要至少 %.1f GB）" % (
                    self._disk_free_gb, MIN_FREE_GB)
                color = "#8BD5A0"
            elif self._disk_free_gb <= 0.0:
                text = "無法確認磁碟空間（需要至少 %.1f GB）" % MIN_FREE_GB
                color = "#FFB020"
            else:
                text = "磁碟空間不足：剩餘 %.1f GB，至少需要 %.1f GB" % (
                    self._disk_free_gb, MIN_FREE_GB)
                color = "#FFB020"
            self.disk_label.setText(text)
            self.disk_label.setStyleSheet(
                "color: %s; font-size: 12px;" % color)

        def _start_install(self):
            if self._installing:
                return
            self._installing = True
            self._close_pending = False
            self._cancel_event = threading.Event()
            self.start_btn.setEnabled(False)
            self.cancel_btn.setEnabled(True)
            self.progress.setValue(0)
            self.stage_label.setText("準備下載並安裝執行環境…")
            self.log_box.appendPlainText(
                "── 開始安裝執行環境（%s）──" % time.strftime("%H:%M:%S"))

            cancel_event = self._cancel_event

            def worker():
                try:
                    slim_runtime.install_runtime(
                        self._paths,
                        on_stage=lambda idx, total, label:
                            self.stage_changed.emit(idx, total, label),
                        on_log=lambda line: self.log_received.emit(line),
                        cancel_event=cancel_event,
                    )
                except Exception as exc:
                    self.install_finished.emit(False, str(exc))
                else:
                    self.install_finished.emit(True, "")

            self._worker = threading.Thread(
                target=worker, daemon=True, name="whispertrad-slim-install")
            self._worker.start()

        def _cancel_install(self):
            if self._installing and self._cancel_event is not None:
                self._cancel_event.set()
                self.cancel_btn.setEnabled(False)
                self.stage_label.setText("正在取消安裝…")
                self.log_box.appendPlainText("正在取消安裝…")

        @QtCore.Slot(int, int, str)
        def _on_stage(self, idx, total, label):
            if self._closing:
                return
            self.progress.setValue(max(0, min(idx - 1, total)))
            self.stage_label.setText("步驟 %d/%d：%s" % (idx, total, label))

        @QtCore.Slot(str)
        def _on_log(self, line):
            if self._closing:
                return
            self.log_box.appendPlainText(line)
            scrollbar = self.log_box.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())

        def _handle_failure(self, message):
            self.stage_label.setText("安裝失敗。")
            self.log_box.appendPlainText("安裝失敗：%s" % message)
            self.start_btn.setText("重試")
            self.start_btn.setEnabled(True)

        @QtCore.Slot(bool, str)
        def _on_install_finished(self, ok, message):
            self._installing = False
            self.cancel_btn.setEnabled(False)
            if self._closing:
                return
            if ok:
                self.progress.setValue(4)
                self.stage_label.setText("安裝完成，正在啟動 WhisperTrad…")
                self.log_box.appendPlainText("安裝完成，正在啟動 WhisperTrad…")
                try:
                    slim_runtime.launch_app(self._paths)
                except Exception as exc:
                    self._handle_failure("啟動 WhisperTrad 失敗：%s" % exc)
                    if self._close_pending:
                        self._closing = True
                        self.close()
                    return
                self._closing = True
                self.close()
                app = QtWidgets.QApplication.instance()
                if app is not None:
                    app.quit()
                return

            if message == "已取消安裝":
                self.stage_label.setText("已取消安裝。")
                self.log_box.appendPlainText("已取消安裝。")
                self.start_btn.setText("開始安裝環境")
            else:
                self._handle_failure(message)

            if self._close_pending:
                self._closing = True
                self.close()
                app = QtWidgets.QApplication.instance()
                if app is not None:
                    app.quit()
            else:
                self.start_btn.setEnabled(True)

        def closeEvent(self, event):
            if self._installing:
                if self._cancel_event is not None:
                    self._cancel_event.set()
                self._close_pending = True
                self.cancel_btn.setEnabled(False)
                self.stage_label.setText("正在取消安裝…")
                self.log_box.appendPlainText("正在取消安裝…")
                event.ignore()
                return
            self._closing = True
            super().closeEvent(event)

    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("WhisperTrad")
    app.setStyle("Fusion")
    window = BootstrapWindow(paths)
    window.show()
    return app.exec()


def main(argv=None):
    """Launch the app fast-path or run the bootstrap UI. Returns exit code."""
    paths = slim_runtime.runtime_paths(exe_dir())
    if slim_runtime.is_runtime_ready(paths):
        slim_runtime.launch_app(paths)
        return 0
    _set_app_user_model_id()
    return _run_bootstrap(paths, argv)


if __name__ == "__main__":
    sys.exit(main())
