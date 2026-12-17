@echo off
REM Builds dist\GH-Songsmith.exe and writes VERSION from the worker. Commit both, push, and every laptop can update.
REM Needs Python and: pip install pyinstaller
cd /d "%~dp0"
python -m PyInstaller --onefile --console --name GH-Songsmith --distpath dist --workpath build --specpath build laptop\songsmith_worker.py
for /f %%v in ('dist\GH-Songsmith.exe --version') do >VERSION echo %%v
echo Built version & type VERSION
