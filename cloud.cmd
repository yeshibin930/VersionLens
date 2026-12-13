@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\lib"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
echo http://127.0.0.1:23654/
python -s launch.py cloud
if errorlevel 1 pause
