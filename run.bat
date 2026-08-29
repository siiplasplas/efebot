@echo off
cd /d "%~dp0"
title efebot
echo Starting efebot...
".venv2\Scripts\python.exe" bot.py
echo.
echo Bot stopped. Press any key to close.
pause >nul
