# Real-download verification of the 模型管理 page pipeline, driven exactly the
# way the GUI drives it: SettingsWindow -> _ModelManagerPage -> _ModelInstall
# worker (threading.Thread + Qt signals) -> model_manager.install ->
# model_hub.HuggingFaceHub (real network) -> registry -> disk. No fakes.
#
# Uses Systran/faster-whisper-tiny (~75 MB CT2, no conversion) so the check is
# a real end-to-end download without a multi-GB wait.
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
REPO = r"D:\Kevin\Git-Repo\WhisperTrad"
sys.path.insert(0, REPO)

from PySide6 import QtCore, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

import model_manager as mm  # noqa: E402
import paths  # noqa: E402
import settings as settings_mod  # noqa: E402
import settings_gui  # noqa: E402
import model_resolution as mr  # noqa: E402


def pump(n=200):
    qapp = QtCore.QCoreApplication.instance()
    for _ in range(n):
        qapp.processEvents()
        time.sleep(0.01)


def main():
    tmp = tempfile.mkdtemp(prefix="wt-real-")
    cfg_path = os.path.join(tmp, "settings.json")
    base = os.path.join(tmp, "models")
    os.makedirs(base, exist_ok=True)

    # fresh install: nothing bundled, nothing registered
    cfg = settings_mod.load_settings(cfg_path)
    print("fresh registry:", settings_mod.installed_models(cfg))
    print("fresh dropdown (frozen semantics):",
          mr.preset_options_for(cfg, frozen=True))
    assert settings_mod.installed_models(cfg) == [], "registry must start empty"
    assert mr.preset_options_for(cfg, frozen=True) == (), \
        "frozen dropdown must be empty before any download"
    print("has_local_model (expect False):", settings_mod.has_local_model(cfg))

    win = settings_gui.SettingsWindow(cfg_path)
    page = win.models_page
    page.search.setText("whisper-tiny")
    pump()
    entry = page._entries.get("whisper-tiny")
    assert entry is not None, "catalog row missing"
    print("row status before install:", page.rows["whisper-tiny"]["status"].text())
    assert page.rows["whisper-tiny"]["status"].text() == "未安裝"

    # real backend; the worker installs into paths.user_models_dir() (frozen
    # layout: models/ next to the exe) — point it at the temp tree
    from model_hub import HuggingFaceHub
    orig_models_dir = paths.user_models_dir
    paths.user_models_dir = lambda: base
    page._backend = HuggingFaceHub(user_dir=base,
                                  log=lambda m: print("  hub:", m))
    page._install_entry(entry)

    t0 = time.time()
    last = [None]

    def watch():
        n = page.rows["whisper-tiny"]["status"].text()
        if n != last[0]:
            print("  status: %-28s %5.1fs" % (n, time.time() - t0))
            last[0] = n

    while time.time() - t0 < 900:
        pump()
        watch()
        if "whisper-tiny" not in page.installing:
            break
    pump()
    watch()
    print("install finished in %.1fs" % (time.time() - t0))

    assert "whisper-tiny" not in page.installing, "install never finished"
    assert page.rows["whisper-tiny"]["status"].text() == "已安裝", \
        "row must flip to 已安裝"

    # registry (from the window's live cfg)
    reg = settings_mod.installed_entry(win.cfg, "whisper-tiny")
    assert reg is not None, "registry entry missing"
    print("registry entry:", {k: reg[k] for k in
                              ("id", "engine", "repo", "builtin", "label")})
    assert reg["builtin"] is False
    assert reg["engine"] == "whisper"

    # files on disk
    src = reg["source_dir"]
    files = sorted(os.listdir(src))
    print("checkpoint dir:", src)
    for f in files:
        print("   %-32s %10d bytes" % (f, os.path.getsize(os.path.join(src, f))))
    total = sum(os.path.getsize(os.path.join(src, f)) for f in files)
    print("total on disk: %.1f MB" % (total / 1e6))
    assert total > 30e6, "downloaded weights look too small"
    assert "model.bin" in files, "CT2 checkpoint missing model.bin"

    # the downloaded model must be selectable in the 模型 page dropdown
    page2_opts = mr.preset_options_for(win.cfg, frozen=True)
    print("dropdown after install (frozen):", page2_opts)
    assert "installed:whisper-tiny" in page2_opts, \
        "downloaded model must be selectable in a frozen build"
    engine, source = mr.resolve(win.cfg, "installed:whisper-tiny")
    print("resolve installed:whisper-tiny ->", (engine, source))
    assert (engine, source) == ("whisper", src)
    label = settings_mod.backend_label(
        {**win.cfg, "model": {**win.cfg["model"], "preset": "installed:whisper-tiny"}})
    print("backend label for the download:", label)
    assert "Faster Whisper Tiny" in label and "local" in label

    # a reopened settings window must show the model in its dropdown
    win.close()
    pump()
    win2 = settings_gui.SettingsWindow(cfg_path)
    ids = [win2.model_page.model.itemData(i)
           for i in range(win2.model_page.model.count())]
    print("reopened window dropdown:", ids)
    assert "installed:whisper-tiny" in ids

    # delete round trip
    cfg2 = mm.uninstall(win2.cfg, "whisper-tiny")
    assert settings_mod.installed_models(cfg2) == []
    assert not os.path.isdir(src), "checkpoint files must be removed"
    print("uninstall: registry empty + files removed")
    assert mr.preset_options_for(cfg2, frozen=True) == ()

    # ... and reinstalling after the delete works (the real user path)
    print("RE-INSTALL after delete ...")
    page3 = win2.models_page
    page3._backend = HuggingFaceHub(user_dir=base, log=lambda m: None)
    page3.search.setText("whisper-tiny")
    pump()
    page3._install_entry(page3._entries["whisper-tiny"])
    t1 = time.time()
    while time.time() - t1 < 900:
        pump()
        if "whisper-tiny" not in page3.installing:
            break
    assert page3.rows["whisper-tiny"]["status"].text() == "已安裝"
    print("re-install ok in %.1fs" % (time.time() - t1))

    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    print("\nREAL DOWNLOAD PIPELINE: PASS")


if __name__ == "__main__":
    main()
