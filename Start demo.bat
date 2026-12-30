@echo off
title CrisisFusion demo - close this window to stop
cd /d "%~dp0"
set GIT_TERMINAL_PROMPT=0
rem Windows reads everything between the outer brackets before it starts, so it is
rem safe if the update replaces this file. The real work is in windows\launch.py.
(
    echo Looking for a newer version. No internet is fine.
    git pull --ff-only
    if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv
    if exist ".venv\Scripts\python.exe" (
        ".venv\Scripts\python.exe" windows\launch.py start
    ) else (
        echo.
        echo Python is missing. Install it from https://www.python.org/downloads/
        echo Then double-click this file again.
    )
    echo.
    echo You can close this window now.
    pause
    exit /b
)
