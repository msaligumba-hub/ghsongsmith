@echo off
setlocal
title GH Songsmith update
REM Downloads the newest GH Songsmith from GitHub and replaces the laptop files.
REM Your songsmith.ini is kept. Close the GH Songsmith worker window first.
set "ACESTEP_DIR=C:\ACE-Step-1.5"
for /f "tokens=1,* delims==" %%a in ('findstr /b /c:"set \"ACESTEP_DIR=" "%~dp0Start-Songsmith.bat"') do set "LINE=%%b"
if defined LINE set "ACESTEP_DIR=%LINE:~0,-1%"

set "PY="
if exist "%ACESTEP_DIR%\python_embedded\python.exe" set "PY=%ACESTEP_DIR%\python_embedded\python.exe"
if not defined PY (
    where py >nul 2>&1 && set "PY=py"
)
if not defined PY set "PY=python"

"%PY%" "%~dp0songsmith_worker.py" --update
echo.
pause
