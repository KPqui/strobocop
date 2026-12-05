@echo off
title STROBOCOP
cd /d "%~dp0app"
rem ------------------------------------------------------------------
rem  STROBOCOP launcher. Double-click. First start sets things up once.
rem  Your settings live in ..\DATA and are never touched by updates.
rem ------------------------------------------------------------------
echo.
echo   STROBOCOP  ^|  UNIT SC-808
set "VENV=%~dp0app\.venv"
if not exist "%VENV%\Scripts\pythonw.exe" goto setup
fc /b "requirements.txt" "%VENV%\.req" >nul 2>nul
if errorlevel 1 goto deps
goto run

:setup
echo   First start: setting things up. This takes a few minutes.
set "PY="
for %%v in (3.12 3.13 3.11) do (
  if not defined PY (
    py -%%v -c "import sys" >nul 2>nul && set "PY=py -%%v"
  )
)
if not defined PY (
  echo   No Python found. Installing Python 3.12 with winget...
  winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
  py -3.12 -c "import sys" >nul 2>nul && set "PY=py -3.12"
)
if not defined PY (
  echo   Could not install Python. Install 3.12 from python.org, then start this again.
  pause
  exit /b 1
)
if exist "%VENV%" rmdir /s /q "%VENV%"
%PY% -m venv "%VENV%"
"%VENV%\Scripts\python.exe" -m pip install --upgrade pip

:deps
echo   Installing the parts STROBOCOP needs...
"%VENV%\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo   Installing failed. Screenshot this window and send it to Claude.
  pause
  exit /b 1
)
copy /y "requirements.txt" "%VENV%\.req" >nul

:run
start "" "%VENV%\Scripts\pythonw.exe" server.py
exit
