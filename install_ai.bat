@echo off
setlocal
cd /d "%~dp0"

echo ==========================================
echo Lucy AI Conversation Setup
echo ==========================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: Could not find .venv\Scripts\python.exe
    echo Copy this file into your existing Lucy/Jarvis folder first.
    pause
    exit /b 1
)

echo Installing/updating the official OpenAI Python package...
".venv\Scripts\python.exe" -m pip install --upgrade openai

if errorlevel 1 (
    echo.
    echo Installation failed.
    pause
    exit /b 1
)

echo.
echo OpenAI Python package installed successfully.
echo Next, run configure_ai_key.bat
pause
