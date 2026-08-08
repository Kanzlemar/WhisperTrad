@echo off
rem ============================================================
rem  WhisperTrad launcher - forces Python 3.10 (ML/DNN deps live here)
rem  Double-click to start. Any existing instance is stopped first
rem  so you never end up with two hooks fighting over Ctrl+Win.
rem ============================================================
cd /d "%~dp0"

set "PY310=C:\Users\kevin\AppData\Local\Programs\Python\Python310\python.exe"

if not exist "%PY310%" (
    echo ERROR: Python 3.10 not found at %PY310%
    pause
    exit /b 1
)

rem ---- stop any running WhisperTrad + its converter subprocess ----
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -like '*whispertrad.py*' -or $_.CommandLine -like '*converter.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

rem ---- start the app with the correct interpreter (front window, so
rem      model preload progress shows in this command prompt) ----
"%PY310%" whispertrad.py