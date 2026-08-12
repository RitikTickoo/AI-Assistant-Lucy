@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    echo Jarvis is not installed yet.
    echo Run install_jarvis.bat first.
    pause
    exit /b 1
)
.venv\Scripts\python.exe jarvis.py
pause
