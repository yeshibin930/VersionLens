@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\lib"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
echo http://127.0.0.1:23653/
python -s launch.py local
if errorlevel 1 pause
