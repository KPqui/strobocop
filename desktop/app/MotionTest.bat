@echo off
title STROBOCOP - walking test for motion light
cd /d "%~dp0"
".venv\Scripts\python.exe" motion_probe.py
pause
