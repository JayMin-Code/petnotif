@echo off
setlocal
cd /d "%~dp0"

title petnotif Setup ^& Builder

set "PY_CMD="
py -3 --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3"
if defined PY_CMD goto found_python
python --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=python"
if defined PY_CMD goto found_python
echo [ERROR] Python 3 is not installed or not in PATH.
echo Install Python 3 from https://www.python.org/downloads/ and check "Add Python to PATH".
pause
exit /b 1
:found_python

if exist "venv\Scripts\python.exe" goto check_exe
echo [1/3] Creating virtual environment...
%PY_CMD% -m venv venv
if %errorlevel% neq 0 pause & exit /b 1

echo [2/3] Installing dependencies...
"venv\Scripts\python.exe" -m pip install -r requirements.txt "pyinstaller>=6.0"
if %errorlevel% neq 0 pause & exit /b 1

:check_exe
if exist "dist\petnotif.exe" goto launch_gui
echo [3/3] Building dist\petnotif.exe for recipient bundles...
"venv\Scripts\python.exe" -m PyInstaller --clean --noconfirm petnotif.spec
if %errorlevel% neq 0 pause & exit /b 1

:launch_gui
echo Launching Setup ^& Builder Wizard...
"venv\Scripts\python.exe" main.py --builder
if %errorlevel% neq 0 pause
