@echo off
setlocal
cd /d "%~dp0"
title G29 Shifter Fix
if not "%~1"=="" goto dispatch
:menu
cls
echo G29 Shifter Fix - Setup and launcher
echo.
echo 1. Start application
echo 2. Install or repair Python environment
echo 3. Install Python 3.12 using WinGet
echo 4. Open official vJoy download page
echo 5. Create desktop shortcut
echo 6. Run unit tests
echo 7. Open online user guide (GitHub)
echo 8. Open configuration and logs folder
echo 9. Exit
echo 0. Open offline user manual
choice /c 1234567890 /n /m "Select an option: "
if errorlevel 10 (call :offline & goto menu)
if errorlevel 9 exit /b 0
if errorlevel 8 (call :config & goto menu)
if errorlevel 7 (call :manual & goto menu)
if errorlevel 6 (call :tests & pause & goto menu)
if errorlevel 5 (call :shortcut & pause & goto menu)
if errorlevel 4 (call :vjoy & pause & goto menu)
if errorlevel 3 (call :python & pause & goto menu)
if errorlevel 2 (call :install & pause & goto menu)
if errorlevel 1 (call :launch & pause & goto menu)
:dispatch
if /i "%~1"=="start" (call :launch & exit /b)
if /i "%~1"=="install" (call :install & exit /b)
if /i "%~1"=="test" (call :tests & exit /b)
if /i "%~1"=="shortcut" (call :shortcut & exit /b)
echo Unknown command.
exit /b 1
:launch
call :checkenv || exit /b 1
".venv\Scripts\python.exe" app.py
exit /b %errorlevel%
:checkenv
if exist ".venv\Scripts\python.exe" exit /b 0
echo Environment missing. Select option 2 first.
exit /b 1
:install
if not exist ".venv\Scripts\python.exe" (
  call :createenv || exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt || exit /b 1
call :tests || exit /b 1
echo Environment ready. Configure vJoy device 1 with at least seven buttons.
exit /b 0
:createenv
py -3.12 -c "import sys; assert sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32" >nul 2>&1
if not errorlevel 1 (
  py -3.12 -m venv .venv
  exit /b
)
python -c "import sys; assert sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32" >nul 2>&1
if not errorlevel 1 (
  python -m venv .venv
  exit /b
)
echo Python 3.12 x64 not found. Select option 3, then reopen this menu.
exit /b 1
:python
where winget >nul 2>&1 || (echo WinGet unavailable. Install Python 3.12 x64 from python.org. & exit /b 1)
winget install --id Python.Python.3.12 --exact --source winget --architecture x64 --accept-package-agreements --accept-source-agreements
if errorlevel 1 exit /b 1
echo If Python was just installed, reopen this menu before selecting option 2.
exit /b %errorlevel%
:vjoy
start "" "https://github.com/BrunnerInnovation/vJoy/releases/tag/v2.2.2.0"
echo Install the signed driver from the release page, then enable device 1 with at least seven buttons.
exit /b 0
:shortcut
call :checkenv || exit /b 1
set "G29_FIX_DIR=%~dp0"
powershell.exe -NoLogo -NoProfile -Command "$ErrorActionPreference='Stop'; $root=$env:G29_FIX_DIR; $app=Join-Path $root 'app.py'; $exe=Join-Path $root '.venv\Scripts\pythonw.exe'; $icon=Join-Path $root 'G29-Shifter-Fix.ico'; foreach($file in @($app,$exe,$icon)) { if(-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw ('Missing file: '+$file) } }; $desktop=[Environment]::GetFolderPath([Environment+SpecialFolder]::DesktopDirectory); $shell=New-Object -ComObject WScript.Shell; $link=$shell.CreateShortcut((Join-Path $desktop 'G29 Shifter Fix.lnk')); $link.TargetPath=$exe; $link.Arguments=([string][char]34)+$app+([string][char]34); $link.WorkingDirectory=$root; $link.IconLocation=$icon+',0'; $link.Description='G29 Shifter Fix - Hybrid reverse for Assetto Corsa'; $link.Save(); Write-Host 'Desktop shortcut created.'"
exit /b %errorlevel%
:tests
call :checkenv || exit /b 1
".venv\Scripts\python.exe" -m unittest discover -s tests -v
exit /b %errorlevel%
:manual
start "" "https://github.com/iisra-dev/G29-Shifter-Fix#readme"
exit /b 0
:offline
start "" "%~dp0docs\User-Manual.html"
exit /b 0
:config
if not exist "%LOCALAPPDATA%\G29ShifterFix" mkdir "%LOCALAPPDATA%\G29ShifterFix"
start "" "%LOCALAPPDATA%\G29ShifterFix"
exit /b 0
