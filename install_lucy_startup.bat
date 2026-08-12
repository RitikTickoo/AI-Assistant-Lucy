@echo off
setlocal
cd /d "%~dp0"

echo ==============================================
echo Lucy Background Startup Setup
echo ==============================================
echo.

if not exist "start_jarvis.bat" (
    echo ERROR: start_jarvis.bat was not found in this folder.
    echo Copy these files into your MAIN Lucy folder first.
    pause
    exit /b 1
)

if not exist "start_lucy_background.vbs" (
    echo ERROR: start_lucy_background.vbs is missing.
    pause
    exit /b 1
)

set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "SHORTCUT=%STARTUP%\Lucy.lnk"
set "TARGET=%SystemRoot%\System32\wscript.exe"
set "VBS=%CD%\start_lucy_background.vbs"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell; " ^
  "$s = $ws.CreateShortcut('%SHORTCUT%'); " ^
  "$s.TargetPath = '%TARGET%'; " ^
  "$s.Arguments = '\"%VBS%\"'; " ^
  "$s.WorkingDirectory = '%CD%'; " ^
  "$s.Description = 'Lucy AI Assistant'; " ^
  "$s.Save()"

if errorlevel 1 (
    echo.
    echo ERROR: Could not create Lucy startup shortcut.
    pause
    exit /b 1
)

echo.
echo Lucy will now start automatically when you sign in to Windows.
echo.
echo Starting Lucy in the background now...
start "" wscript.exe "%CD%\start_lucy_background.vbs"

echo.
echo Done.
echo You can continue using your laptop normally.
echo.
echo To disable automatic startup later, run:
echo remove_lucy_startup.bat
echo.
pause
