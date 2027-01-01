@echo off
setlocal
cd /d "%~dp0"
if exist "venv\Scripts\python.exe" (
    set "PY_CMD=venv\Scripts\python.exe"
    goto found_python
)
set "PY_CMD="
py -3 --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3"
if defined PY_CMD goto found_python
python --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=python"
if defined PY_CMD goto found_python
echo [ERROR] Python 3 is not installed or not in PATH.
echo Run setup.bat first or install Python 3 from https://www.python.org/downloads/.
pause
exit /b 1
:found_python
echo Starting Desktop Pet...
start "" %PY_CMD% main.py
