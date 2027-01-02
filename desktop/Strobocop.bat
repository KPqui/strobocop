@echo off
title STROBOCOP
cd /d "%~dp0app"
rem ------------------------------------------------------------------
rem  STROBOCOP launcher. Double-click. First start sets things up once.
rem  Started by hand it looks for a newer version on GitHub (KPqui/strobocop) and asks before installing it.
rem  Your settings live in ..\DATA and are never touched by updates.
rem ------------------------------------------------------------------
echo.
echo   STROBOCOP  ^|  UNIT SC-808
set "VENV=%~dp0app\.venv"
rem Nothing new without a yes. A hidden start (Windows sign-in) does not even look; a first start has nothing to ask.
if /i "%~1"=="--background" goto ready
if not exist "%VENV%\Scripts\python.exe" goto ready
echo   Checking for updates...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; try { $z=Join-Path $env:TEMP 'strobocop_main.zip'; $x=Join-Path $env:TEMP 'strobocop_main'; Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/KPqui/strobocop/archive/refs/heads/main.zip' -OutFile $z -TimeoutSec 60; if (Test-Path $x) { Remove-Item $x -Recurse -Force }; Expand-Archive -Path $z -DestinationPath $x -Force } catch { exit 1 }"
if errorlevel 1 (
  echo   Could not reach GitHub - starting the version you have.
) else (
  "%VENV%\Scripts\python.exe" updater.py "%TEMP%\strobocop_main\strobocop-main\desktop"
)
:ready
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
  echo   Installing failed. Check the internet connection, then start Strobocop.bat again.
  pause
  exit /b 1
)
copy /y "requirements.txt" "%VENV%\.req" >nul

:run
start "" "%VENV%\Scripts\pythonw.exe" server.py %*
cd /d "%~dp0"
if exist "Strobocop.new.bat" (
  fc /b "Strobocop.new.bat" "Strobocop.bat" >nul 2>nul && del "Strobocop.new.bat"
  if exist "Strobocop.new.bat" start "" /min cmd /c "timeout /t 2 >nul & move /y Strobocop.new.bat Strobocop.bat >nul"
)
exit
