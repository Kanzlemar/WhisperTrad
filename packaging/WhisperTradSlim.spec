# PyInstaller spec for the Slim WhisperTrad launcher (onedir, windowed).
# Produces only the launcher exe + PySide6 Core/Gui/Widgets; the AI runtime
# (torch / CUDA / funasr / faster-whisper / ...) is installed on first run by
# the bundled uv.exe into runtime/ (packaging/slim_runtime.py).
import os

project_root = os.path.abspath(os.path.join(SPECPATH, os.pardir))
packaging_dir = os.path.abspath(SPECPATH)
icon_path = os.path.join(project_root, "assets", "whispertrad.ico")
entrypoint = os.path.join(packaging_dir, "slim_launcher.py")

EXCLUDES = [
    "torch",
    "torchaudio",
    "torchvision",
    "nvidia",
    "funasr",
    "faster_whisper",
    "ctranslate2",
    "transformers",
    "tokenizers",
    "safetensors",
    "huggingface_hub",
    "numpy",
    "scipy",
    "sklearn",
    "librosa",
    "numba",
    "llvmlite",
    "onnxruntime",
    "PIL",
    "cv2",
    "av",
    "jieba",
    "opencc",
    "sounddevice",
    "pystray",
    "qfluentwidgets",
    "tkinter",
    "speechbrain",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineCore",
    "PySide6.QtQuick",
    "PySide6.QtQml",
    "PySide6.QtMultimedia",
    "PySide6.Qt3DCore",
    "PySide6.QtCharts",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtNetwork",
    "PySide6.QtSvg",
    "PySide6.QtOpenGL",
    "PySide6.QtPdf",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtXml",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtUiTools",
]

a = Analysis(
    [entrypoint],
    pathex=[project_root, packaging_dir],
    binaries=[],
    datas=[(icon_path, "assets")],
    hiddenimports=["slim_runtime", "runtime_deps"],
    hookspath=[],
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)

# Strip build-time artifacts that are never loaded at runtime.
_DROP_SUFFIXES = (".lib", ".h", ".hpp", ".pdb")


def _keep_bundle_entry(entry):
    dest = entry[0].replace("\\", "/").lower()
    return not dest.endswith(_DROP_SUFFIXES)


a.binaries = [e for e in a.binaries if _keep_bundle_entry(e)]
a.datas = [e for e in a.datas if _keep_bundle_entry(e)]

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="WhisperTrad",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=icon_path,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="WhisperTrad",
)
