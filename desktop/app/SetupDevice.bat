@echo off
title STROBOCOP - vacation device
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run Strobocop.bat once first.
  pause
  exit /b 1
)
echo   Getting the tools for the device...
".venv\Scripts\python.exe" -m pip install -q "esptool==4.8.1" "mpremote==1.24.1"
if errorlevel 1 (
  echo   No internet? Could not get the tools.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" device\setup_device.py
pause
