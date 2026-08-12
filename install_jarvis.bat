@echo off
setlocal
cd /d "%~dp0"

echo ==========================================
echo Installing Jarvis Windows Starter
echo ==========================================

where py >nul 2>nul
if %errorlevel%==0 (
    set PYTHON_CMD=py
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        set PYTHON_CMD=python
    ) else (
        echo Python was not found.
        echo Install Python 3.11 or 3.12 from python.org, then run this file again.
        pause
        exit /b 1
    )
)

if not exist .venv (
    %PYTHON_CMD% -m venv .venv
)

call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt

echo.
echo Installation complete.
echo Run start_jarvis.bat to launch Jarvis.
pause
