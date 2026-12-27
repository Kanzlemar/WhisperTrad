# PyInstaller spec for WhisperTrad portable (onedir, windowed).
# Generated-style spec kept explicit so the build is one reproducible command:
#     pyinstaller packaging/WhisperTrad.spec --distpath dist --workpath build
#
# The nvidia CUDA DLL packages and the funasr/torch importables are collected
# explicitly (the frozen app has no site-packages to fall back on). The bundle
# ships NO model checkpoints: users download models in-app via Settings →
# 模型管理. A fresh settings.json + build stamp land at the folder root after
# the COLLECT step (packaging/build.py).
from PyInstaller.utils.hooks import collect_all, collect_data_files
import os

project_root = os.path.abspath(os.path.join(SPECPATH, os.pardir))

nvidia_datas, nvidia_bins, _ = collect_all("nvidia.cublas")
cudnn_datas, cudnn_bins, _ = collect_all("nvidia.cudnn")
nvrtc_datas, nvrtc_bins, _ = collect_all("nvidia.cuda_nvrtc")
torch_datas, torch_bins, _ = collect_all("torch")
torchaudio_datas, torchaudio_bins, torchaudio_hidden = collect_all("torchaudio")
funasr_datas, funasr_bins, funasr_hidden = collect_all("funasr")
# faster-whisper's VAD model (silero_vad_v6.onnx) is a data file resolved at
# transcribe time from faster_whisper/assets; without this the frozen build
# dies with NoSuchFile on every vad_filter=True transcription.
fw_datas = collect_data_files("faster_whisper")
# In-app CT2 conversion for the 模型管理 feature (model_hub imports these
# lazily, so static analysis alone would miss them). transformers + tokenizers
# + safetensors must ride in the bundle or re-downloading a bundled fine-tune
# fails on end-user machines.
transformers_datas, transformers_bins, transformers_hidden = collect_all("transformers")
tok_datas, tok_bins, tok_hidden = collect_all("tokenizers")
safe_datas, safe_bins, safe_hidden = collect_all("safetensors")

icon_path = os.path.join(project_root, "assets", "whispertrad.ico")

datas = (nvidia_datas + cudnn_datas + nvrtc_datas
         + torch_datas + torchaudio_datas + funasr_datas + fw_datas
         + transformers_datas + tok_datas + safe_datas
         + [(icon_path, "assets")])
binaries = (nvidia_bins + cudnn_bins + nvrtc_bins
            + torch_bins + torchaudio_bins + funasr_bins
            + transformers_bins + tok_bins + safe_bins)
hiddenimports = (funasr_hidden + torchaudio_hidden
                 + transformers_hidden + tok_hidden + safe_hidden)

a = Analysis(
    [os.path.join(project_root, "whispertrad.py")],
    pathex=[project_root],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)

# Strip build-time artifacts that are never loaded at runtime (~802 MB across
# torch/lib/dnnl.lib, headers, PDBs, and torch/testing), keeping every DLL/PYD
# and runtime asset intact.
_DROP_SUFFIXES = (".lib", ".h", ".hpp", ".pdb")
_DROP_PREFIXES = ("torch/include/", "torch/testing/")


def _keep_bundle_entry(entry):
    dest = entry[0].replace("\\", "/").lower()
    if dest.endswith(_DROP_SUFFIXES):
        return False
    if dest.startswith(_DROP_PREFIXES):
        return False
    return True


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