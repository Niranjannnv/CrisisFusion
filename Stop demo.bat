@echo off
title Stop the CrisisFusion demo
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" windows\launch.py stop
) else (
    echo The demo was never started from this folder.
)
echo.
pause
