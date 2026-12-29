# 01 — Venv 與 Slim 啟動器最小 Seams（`paths` / `transcriber` / `autostart`）

Status: done

## 目標
令 WhisperTrad 喺「`app/` 源碼 + 獨立 `runtime/venv` + 外部 `WhisperTrad.exe`」佈局下正確運作，且對現有 dev 同 frozen 行為 100% 無回歸。

## 範圍
- `paths.py`
  - 支援環境變數 `WHISPERTRAD_USER_ROOT`：只喺 `root_dir is None` 且非 frozen 時生效；設 `user_root = os.path.abspath(env_val)`，而 `root` 保持為 `paths.py` 所在目錄（`app/`）。
  - `settings_file`、`wav_scratch`、`log_path`、`build_stamp_file`、`user_models_dir` 全數位於 `user_root`；`app_icon_file` 留喺 `root`。
  - 喺 `user_root` 與 `root` 分離時，`user_models_dir` 用 `os.path.join(user_root, "models")`（而非 `.models`）？或者保留 `.models`？用 `models` 更乾淨直覺（當 `user_root != root_dir` 且 `not is_frozen` 時用 `models`）！
- `transcriber.py`
  - `nvidia_bin_dirs()` 喺非 frozen 時優先檢查 `sys.prefix`（`os.path.join(sys.prefix, "Lib", "site-packages")`），若 `sys.base_prefix != sys.prefix` 且 `sys.prefix` 下搵唔到對應 dir，再 fallback / 附加 `sys.base_prefix`。
- `autostart.py`
  - `_command_string(...)` 喺非 frozen 時，若 `os.environ.get("WHISPERTRAD_LAUNCHER_EXE")` 非空，回傳 `'"%s"' % os.path.abspath(val)`（讓開機自啟動註冊 `WhisperTrad.exe`，而非 `runtime/venv/Scripts/pythonw.exe`）。
- 測試：`test_paths.py`、`test_transcriber.py`、`test_autostart.py` 補齊正向＋負面測試（unset 時行為不變、frozen 時忽略 env override）。
