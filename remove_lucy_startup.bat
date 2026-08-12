@echo off
setlocal

set "SHORTCUT=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\Lucy.lnk"

if exist "%SHORTCUT%" (
    del "%SHORTCUT%"
    echo Lucy automatic startup has been disabled.
) else (
    echo Lucy startup shortcut was not found. It may already be disabled.
)

echo.
echo This does NOT delete Lucy or stop a Lucy instance that is already running.
pause
