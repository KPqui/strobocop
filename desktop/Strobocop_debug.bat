@echo off
rem STROBOCOP with a visible console. Use this if nothing opens: it shows the error.
cd /d "%~dp0app"
if not exist ".venv\Scripts\python.exe" (
  echo Run Strobocop.bat once first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" server.py
pause
