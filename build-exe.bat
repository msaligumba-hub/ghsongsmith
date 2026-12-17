@echo off
REM Builds dist\GH-Songsmith.exe and writes VERSION from the worker. Commit both, push, and every laptop can update.
REM Needs Python and: pip install pyinstaller
cd /d "%~dp0"
python -m PyInstaller --onefile --noconsole --icon "%~dp0laptop\icon.ico" --hidden-import pystray._win32 --name GH-Songsmith --distpath build\out --workpath build --specpath build --paths laptop laptop\songsmith_app.py
if errorlevel 1 exit /b 1
if not exist dist mkdir dist
copy /y build\out\GH-Songsmith.exe dist\GH-Songsmith.exe >nul
for /f %%v in ('python laptop\songsmith_app.py --version') do >VERSION echo %%v
echo Built version & type VERSION
