@echo off
setlocal
cd /d "%~dp0"

title petnotif Setup ^& Builder

where py >nul 2>&1
if %errorlevel%==0 (
    set "PY_CMD=py"
) else (
    where python >nul 2>&1
    if %errorlevel%==0 (
        set "PY_CMD=python"
    ) else (
        echo [ERROR] Python 3 is not installed or not in PATH.
        pause
        exit /b 1
    )
)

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
