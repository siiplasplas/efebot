@echo off
cd /d "%~dp0"
title efebot
echo Efebot baslatiliyor...
".venv2\Scripts\python.exe" bot2.py
echo.
echo Bot durdu. Kapatmak icin bir tusa bas.
pause >nul
