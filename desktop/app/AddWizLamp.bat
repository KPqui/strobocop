@echo off
title STROBOCOP - add WiZ / Philips Smart LED bulbs
cd /d "%~dp0"
echo.
echo   STROBOCOP: looks for Philips WiZ bulbs in your Wi-Fi and adds them. Your other lamps stay as they are.
echo   In the WiZ app: Settings ^> Security ^> Allow local communication = ON.
echo.
"%~dp0.venv\Scripts\python.exe" wiz_probe.py
