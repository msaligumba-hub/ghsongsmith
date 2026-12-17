@echo off
setlocal
title GH Songsmith worker
REM ===================================================================
REM  GH Songsmith - starts the song AI (ACE-Step) and the worker.
REM  Change the next line if you put ACE-Step somewhere else.
set "ACESTEP_DIR=C:\ACE-Step-1.5"
REM ===================================================================

if not exist "%ACESTEP_DIR%\start_api_server.bat" (
    echo.
    echo  Could not find ACE-Step in %ACESTEP_DIR%
    echo  Open this file in Notepad and fix the ACESTEP_DIR line. See SETUP.md, step 2.
    echo.
    pause
    exit /b 1
)
if not exist "%~dp0songsmith.ini" (
    echo.
    echo  songsmith.ini is missing. Copy songsmith.example.ini to songsmith.ini
    echo  and fill in the two lines under [site]. See SETUP.md, step 4.
    echo.
    pause
    exit /b 1
)

REM Start ACE-Step in its own window, unless it is already running.
curl -s -m 3 http://127.0.0.1:8001/health >nul 2>&1
if errorlevel 1 (
    echo Starting ACE-Step in a second window...
    start "ACE-Step song AI - keep this open" /D "%ACESTEP_DIR%" cmd /c start_api_server.bat
) else (
    echo ACE-Step is already running.
)

REM Use the Python that comes with ACE-Step, so nothing else needs installing.
set "PY="
if exist "%ACESTEP_DIR%\python_embedded\python.exe" set "PY=%ACESTEP_DIR%\python_embedded\python.exe"
if not defined PY (
    where py >nul 2>&1 && set "PY=py"
)
if not defined PY set "PY=python"

echo Starting the GH Songsmith worker. Keep this window open while you want songs made.
echo Press Ctrl+C to stop.
echo.
REM This file already started ACE-Step, so the worker must not start a second one.
set "SONGSMITH_ENGINE_STARTED=1"
"%PY%" "%~dp0songsmith_worker.py"
echo.
pause
