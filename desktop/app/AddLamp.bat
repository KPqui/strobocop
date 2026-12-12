@echo off
title STROBOCOP - add a lamp
cd /d "%~dp0"
echo.
echo   STROBOCOP: looks for NEW Govee bulbs and adds them. Your other lamps stay as they are.
echo   Close the Govee app on your phone first.
echo.
"%~dp0.venv\Scripts\python.exe" ble_probe.py
