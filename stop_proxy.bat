@echo off
setlocal

cd /d "%~dp0"
set "PROJECT_DIR=%~dp0"
set "CADDY_ADMIN_ADDRESS=127.0.0.1:2019"
set "CADDY_BIN="

echo.
echo ==========================================
echo  3D Filament Inventory - Stop Caddy Proxy
echo ==========================================
echo.

call :PortIsListening 80
if not errorlevel 1 goto :AlreadyStopped

call :ResolveCaddyBin
if errorlevel 1 goto :MissingCaddy

echo [Stop] Requesting Caddy shutdown via %CADDY_ADMIN_ADDRESS% ...
"%CADDY_BIN%" stop --address %CADDY_ADMIN_ADDRESS% >nul 2>&1
if errorlevel 1 goto :StopFailed

timeout /t 1 >nul
call :PortIsListening 80
if errorlevel 1 goto :StillListening

echo [Done] Caddy proxy stopped.
endlocal
exit /b 0

:AlreadyStopped
echo [Info] Nothing is listening on port 80 right now.
endlocal
exit /b 0

:MissingCaddy
echo [Error] Caddy was not found, so the proxy could not be stopped through the admin API.
echo Put caddy.exe back on PATH or in the project folder, then rerun this script.
endlocal
exit /b 1

:StopFailed
echo [Error] Caddy did not accept the stop request at %CADDY_ADMIN_ADDRESS%.
echo Run check_proxy.bat to confirm which process owns port 80.
endlocal
exit /b 1

:StillListening
echo [Error] Port 80 is still listening after the stop request.
echo Run check_proxy.bat to inspect the current listener.
endlocal
exit /b 1

:ResolveCaddyBin
if exist "%PROJECT_DIR%caddy\caddy.exe" (
    set "CADDY_BIN=%PROJECT_DIR%caddy\caddy.exe"
    exit /b 0
)
if exist "%PROJECT_DIR%caddy.exe" (
    set "CADDY_BIN=%PROJECT_DIR%caddy.exe"
    exit /b 0
)
for /f "usebackq delims=" %%I in (`powershell -NoProfile -Command "Get-ChildItem -Path \"$env:LOCALAPPDATA\Microsoft\WinGet\Packages\CaddyServer.Caddy*\caddy.exe\" -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName"`) do (
    set "CADDY_BIN=%%I"
    exit /b 0
)
for /f "delims=" %%I in ('where caddy 2^>nul') do (
    set "CADDY_BIN=%%I"
    exit /b 0
)
exit /b 1

:PortIsListening
setlocal
set "_PORT=%~1"
powershell -NoProfile -Command "try { if (Get-NetTCPConnection -LocalPort %_PORT% -State Listen -ErrorAction SilentlyContinue) { exit 1 }; exit 0 } catch { exit 0 }" >nul 2>&1
set "_EXIT=%ERRORLEVEL%"
endlocal & exit /b %_EXIT%