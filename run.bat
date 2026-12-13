@echo off
cd /d "%~dp0"
title SoldierBOY Konusan
echo Starting efebot...
".venv\Scripts\python.exe" -u bot.py 2>&1 | powershell -NoProfile -Command "$input | Tee-Object -FilePath '%TEMP%\konusan.log'"
echo.
echo Bot stopped. Press any key to close.
pause >nul
