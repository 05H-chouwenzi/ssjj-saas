@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" "%~dp0check_live.py"
pause
