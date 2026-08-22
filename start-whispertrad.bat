@echo off
rem ============================================================
rem  WhisperTrad launcher - forces Python 3.10 (ML/DNN deps live here)
rem  Double-click to start; that's all it does. The app itself
rem  owns single-instance-ness: a second launch pings the running
rem  one (it pops a bubble) and exits, so nothing is ever killed.
rem  Uses pythonw.exe (windowed) so no console window stays open;
rem  the app writes all diagnostics to app.log. Stop the app via
rem  the tray icon's 退出 menu item.
rem ============================================================
cd /d "%~dp0"

set "PY310W=C:\Users\kevin\AppData\Local\Programs\Python\Python310\pythonw.exe"

if not exist "%PY310W%" (
    echo ERROR: Python 3.10 not found at %PY310W%
    pause
    exit /b 1
)

start "" "%PY310W%" whispertrad.py
