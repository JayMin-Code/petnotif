@echo off
setlocal
set "SRC=%~dp0"
set "APP=%LOCALAPPDATA%\petnotif"
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
for %%F in (petnotif.exe settings.json config.json) do if not exist "%SRC%%%F" goto fail
if not exist "%APP%" mkdir "%APP%" || goto fail
taskkill /im petnotif.exe /f >nul 2>&1
taskkill /im CatPet.exe /f >nul 2>&1
del "%STARTUP%\CatPet.bat" >nul 2>&1
timeout /t 2 >nul
copy /y "%SRC%petnotif.exe" "%APP%\" >nul || goto fail
copy /y "%SRC%settings.json" "%APP%\" >nul || goto fail
if not exist "%APP%\config.json" copy "%SRC%config.json" "%APP%\" >nul || goto fail
if exist "%SRC%gifs" (
  robocopy "%SRC%gifs" "%APP%\gifs" /e /xc /xn /xo >nul
  if errorlevel 8 goto fail
)
if exist "%SRC%sprites" (
  robocopy "%SRC%sprites" "%APP%\sprites" /e /is >nul
  if errorlevel 8 goto fail
)
>"%STARTUP%\petnotif.bat" echo @start "" "%%LOCALAPPDATA%%\petnotif\petnotif.exe"
start "" "%APP%\petnotif.exe"
echo Done! petnotif is installed.
pause
exit /b 0
:fail
echo Something went wrong. Extract the whole ZIP first, then run install.bat again.
pause
exit /b 1
