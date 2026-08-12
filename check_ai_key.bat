@echo off
echo ==========================================
echo Lucy API Key Check
echo ==========================================
echo.
if defined OPENAI_API_KEY (
    echo OPENAI_API_KEY is available in this terminal.
) else (
    echo OPENAI_API_KEY is NOT available in this terminal.
    echo.
    echo If you just configured it, CLOSE this terminal and open a new one.
)
echo.
pause
