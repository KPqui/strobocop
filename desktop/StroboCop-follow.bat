@echo off
rem STROBOCOP for Crate Boy's PLAY: starts STROBOCOP hidden in the tray (it updates itself first).
rem It follows Crate Boy's play clock by itself; no window, nothing to click. If it already runs, nothing happens.
rem Crate Boy looks for this file in ...\Desktop\Claudia\StroboCop. It finds Strobocop.bat next to it or below it.
setlocal
set "SC="
if exist "%~dp0Strobocop.bat" set "SC=%~dp0Strobocop.bat"
if not defined SC for /r "%~dp0" %%f in (Strobocop.bat) do if not defined SC if exist "%%f" set "SC=%%f"
if not defined SC exit /b 1
powershell -NoProfile -WindowStyle Hidden -Command "Start-Process -WindowStyle Hidden -FilePath $env:SC -ArgumentList '--background'"
exit /b 0
