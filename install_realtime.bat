@echo off
setlocal
cd /d "%~dp0"

echo ==============================================
echo Lucy v9 Realtime Conversation Setup
echo ==============================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: .venv was not found in this folder.
    echo Copy these files into your existing Lucy folder first.
    pause
    exit /b 1
)

echo Installing/updating websocket-client...
".venv\Scripts\python.exe" -m pip install --upgrade websocket-client
if errorlevel 1 (
    echo websocket-client installation failed.
    pause
    exit /b 1
)

echo.
echo Checking PyAudio...
".venv\Scripts\python.exe" -c "import pyaudio; print('PyAudio ready')" >nul 2>nul
if errorlevel 1 (
    echo PyAudio is missing. Attempting to install it...
    ".venv\Scripts\python.exe" -m pip install pyaudio
    if errorlevel 1 (
        echo PyAudio installation failed.
        pause
        exit /b 1
    )
)

echo.
echo Realtime dependencies are ready.
echo Start Lucy normally with start_jarvis.bat
pause
