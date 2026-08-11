@echo off
rem ============================================================
rem  WhisperTrad launcher - forces Python 3.10 (ML/DNN deps live here)
rem  Double-click to start. Any existing instance is stopped first
rem  so you never end up with two hooks fighting over Ctrl+Win.
rem  Uses pythonw.exe (windowed) so no console window stays open;
rem  the app writes all diagnostics to app.log.
rem ============================================================
cd /d "%~dp0"

set "PY310W=C:\Users\kevin\AppData\Local\Programs\Python\Python310\pythonw.exe"

if not exist "%PY310W%" (
    echo ERROR: Python 3.10 not found at %PY310W%
    pause
    exit /b 1
)

rem ---- stop any running WhisperTrad instance (single hook per machine) ----
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Get-CimInstance Win32_Process | Where-Object { ($_.Name -match '^pythonw?\.exe$') -and ($_.CommandLine -like '*whispertrad.py*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

rem ---- start the app windowed (no console; app.log carries all output) ----
start "" "%PY310W%" whispertrad.py
