@echo off
setlocal
cd /d "%~dp0" || (pause & exit /b 1)
title JunkVend Dashboards

where py >nul 2>&1
if not errorlevel 1 (
    py -3.12 -c "import fastapi, uvicorn, websockets" >nul 2>&1
    if not errorlevel 1 goto python312
)

python -c "import fastapi, uvicorn, websockets" >nul 2>&1
if not errorlevel 1 goto default_python

echo [ERROR] No Python installation with the dashboard dependencies was found.
echo In PowerShell, install them with:
echo   py -3.12 -m pip install fastapi uvicorn websockets
echo If you use python instead of py -3.12, use python -m pip.
pause
exit /b 1

:python312
py -3.12 -u rpi\dashboard_server.py --host 127.0.0.1 %*
goto stopped

:default_python
python -u rpi\dashboard_server.py --host 127.0.0.1 %*

:stopped
set "EXIT_CODE=%ERRORLEVEL%"
echo.
echo JunkVend stopped ^(exit code %EXIT_CODE%^). Keep this window open while using the dashboards.
pause
exit /b %EXIT_CODE%
