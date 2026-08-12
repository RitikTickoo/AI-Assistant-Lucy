@echo off
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" lucy_voice_test.py
) else (
    py lucy_voice_test.py 2>nul
    if errorlevel 1 python lucy_voice_test.py
)
