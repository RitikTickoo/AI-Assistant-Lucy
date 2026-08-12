@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo Lucy v10.1 Official OpenAI Realtime SDK Setup
echo ==================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: .venv was not found.
    echo Copy this file into your main Lucy folder first.
    pause
    exit /b 1
)

echo Upgrading the official OpenAI SDK with Realtime support...
".venv\Scripts\python.exe" -m pip install --upgrade "openai[realtime]"

if errorlevel 1 (
    echo.
    echo ERROR: OpenAI Realtime SDK installation failed.
    pause
    exit /b 1
)

echo.
echo Checking PyAudio...
".venv\Scripts\python.exe" -c "import pyaudio; print('PyAudio OK')" >nul 2>nul

if errorlevel 1 (
    echo Installing PyAudio...
    ".venv\Scripts\python.exe" -m pip install --upgrade pyaudio

    if errorlevel 1 (
        echo.
        echo ERROR: PyAudio installation failed.
        pause
        exit /b 1
    )
)

echo.
echo Installed versions:
".venv\Scripts\python.exe" -c "import openai, pyaudio; print('OpenAI:', openai.__version__); print('PyAudio: OK'); print('Realtime SDK:', hasattr(openai.AsyncOpenAI(), 'realtime'))"

echo.
echo Official Realtime dependencies are ready.
echo Replace jarvis.py with the v10.1 file, then run start_jarvis.bat.
pause
