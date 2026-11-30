@echo off
rem TERRA-CORE AgriSat pendrive: double-click this file.
rem It opens the TERRA-CORE animation FULL SCREEN with no browser bars (Microsoft Edge or Google Chrome in kiosk mode).
rem Close it with Alt+F4.
setlocal
cd /d "%~dp0"
set "ROOT=%~dp0"
set "ROOT=%ROOT:\=/%"
set "URL=file:///%ROOT%demo/welcome.html"
set "PROFILE=%TEMP%\terra-core-kiosk"

rem First time on this PC only: offer to start TERRA-CORE by itself whenever this pendrive is plugged in. Default is No after 8 seconds.
if not exist "%LOCALAPPDATA%\TERRA-CORE\autostart.json" if not exist "%LOCALAPPDATA%\TERRA-CORE\noask" call :offer

set "EDGE="
if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" set "EDGE=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
if defined EDGE (
  start "" "%EDGE%" --kiosk "%URL%" --edge-kiosk-type=fullscreen --autoplay-policy=no-user-gesture-required --user-data-dir="%PROFILE%" --no-first-run --disable-features=msEdgeSyncPromo
  exit /b 0
)

set "CHROME="
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if exist "%LocalAppData%\Google\Chrome\Application\chrome.exe" set "CHROME=%LocalAppData%\Google\Chrome\Application\chrome.exe"
if defined CHROME (
  start "" "%CHROME%" --kiosk "%URL%" --autoplay-policy=no-user-gesture-required --user-data-dir="%PROFILE%" --no-first-run
  exit /b 0
)

rem no Edge or Chrome found: open in the normal browser (press F11 for full screen)
start "" "%URL%"
exit /b 0

:offer
echo.
echo   Start TERRA-CORE automatically whenever THIS pendrive is plugged into THIS PC?
echo   Only this exact pendrive, only for your Windows user, no administrator needed. You can undo it any time.
choice /C YN /T 8 /D N /M "  Y = yes, N = no. You are asked only once"
if errorlevel 2 (
  mkdir "%LOCALAPPDATA%\TERRA-CORE" 2>nul
  echo no> "%LOCALAPPDATA%\TERRA-CORE\noask"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0launcher\autostart_install.ps1"
)
exit /b 0
