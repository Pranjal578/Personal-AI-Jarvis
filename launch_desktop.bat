@echo off
title Jarvis Launcher
echo =========================================
echo  Starting Jarvis Personal AI Companion...
echo =========================================
cd /d "%~dp0"
.venv\Scripts\python.exe main.py
if %ERRORLEVEL% neq 0 (
    echo.
    echo [ERROR] Jarvis exited with code %ERRORLEVEL%
    pause
)
