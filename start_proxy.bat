@echo off
setlocal

cd /d "%~dp0"
set "PROJECT_DIR=%~dp0"
set "LOG_DIR=%PROJECT_DIR%logs"
set "PROXY_LOG=%LOG_DIR%\caddy_proxy.log"
set "PROXY_LOG_MAX_BYTES=524288"
set "CADDYFILE=%PROJECT_DIR%Caddyfile"
set "UPSTREAM_URL=http://127.0.0.1:54838"
set "LOCAL_PROXY_URL=http://127.0.0.1"
set "FRIENDLY_PROXY_URL=http://filamentdashboard"
set "CADDY_ADMIN_ADDRESS=127.0.0.1:2019"
set "CADDY_BIN="

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"
call :RotateLog "%PROXY_LOG%" "%PROXY_LOG_MAX_BYTES%"

echo.
echo ===========================================
echo  3D Filament Inventory - Start Caddy Proxy
echo ===========================================
echo.

if not exist "%CADDYFILE%" goto :MissingConfig

call :ResolveCaddyBin
if errorlevel 1 goto :MissingCaddy

echo [Check] Verifying dashboard upstream at %UPSTREAM_URL% ...
call :CheckUrl "%UPSTREAM_URL%"
if errorlevel 1 goto :UpstreamUnavailable

echo [Check] Ensuring port 80 is free ...
call :PortIsListening 80
if errorlevel 1 goto :Port80Busy

echo [Check] Ensuring Caddy admin port 2019 is free ...
call :PortIsListening 2019
if errorlevel 1 goto :AdminPortBusy

echo [Start] Launching Caddy with %CADDY_BIN%
start "FILAMENT_HOST_PROXY_80" /min cmd /c ""%CADDY_BIN%" run --config "%CADDYFILE%" --adapter caddyfile >> "%PROXY_LOG%" 2>&1"

timeout /t 2 >nul

echo [Check] Verifying local proxy URL at %LOCAL_PROXY_URL% ...
call :CheckUrl "%LOCAL_PROXY_URL%"
if errorlevel 1 goto :ProxyFailed

echo.
echo [Done] Caddy reverse proxy started.
echo Local proxy URL: %LOCAL_PROXY_URL%
echo Friendly LAN URL: %FRIENDLY_PROXY_URL%  ^(requires LAN name resolution^)
echo Upstream dashboard URL: %UPSTREAM_URL%
echo Admin API for stop/check scripts: http://%CADDY_ADMIN_ADDRESS%
echo.
echo For proxy-only dashboard exposure on the host PC, start the dashboard on loopback:
echo   set FILAMENT_DASHBOARD_HOST=127.0.0.1 ^&^& start_host_services.bat
echo.
echo No firewall rules were changed automatically.
echo To allow LAN laptops to use port 80 on Private networks only, run:
echo   netsh advfirewall firewall add rule name="Filament Dashboard Caddy HTTP" dir=in action=allow protocol=TCP localport=80 profile=private
echo.

endlocal
exit /b 0

:MissingConfig
echo [Error] Caddyfile not found: %CADDYFILE%
endlocal
exit /b 1

:MissingCaddy
echo [Error] Caddy was not found.
echo Put caddy.exe in one of these locations or add it to PATH:
echo   %PROJECT_DIR%caddy\caddy.exe
echo   %PROJECT_DIR%caddy.exe
echo   PATH
endlocal
exit /b 1

:UpstreamUnavailable
echo [Error] The Streamlit dashboard is not reachable at %UPSTREAM_URL%.
echo Start the host services first with start_host_services.bat.
endlocal
exit /b 1

:Port80Busy
echo [Error] Port 80 is already in use on this machine.
echo Stop the other listener before starting Caddy.
endlocal
exit /b 1

:AdminPortBusy
echo [Error] Port 2019 is already in use, so the Caddy admin API address is unavailable.
echo Stop the other listener or change the Caddy admin address intentionally.
endlocal
exit /b 1

:ProxyFailed
echo [Error] Caddy was launched but %LOCAL_PROXY_URL% did not respond in time.
echo Check %PROXY_LOG% for startup errors.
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

:CheckUrl
setlocal
set "_URL=%~1"
powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; try { $response = Invoke-WebRequest -UseBasicParsing -Uri '%_URL%' -TimeoutSec 5; if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 500) { exit 0 }; exit 1 } catch { exit 1 }" >nul 2>&1
set "_EXIT=%ERRORLEVEL%"
endlocal & exit /b %_EXIT%

:PortIsListening
setlocal
set "_PORT=%~1"
powershell -NoProfile -Command "try { if (Get-NetTCPConnection -LocalPort %_PORT% -State Listen -ErrorAction SilentlyContinue) { exit 1 }; exit 0 } catch { exit 0 }" >nul 2>&1
set "_EXIT=%ERRORLEVEL%"
endlocal & exit /b %_EXIT%

:RotateLog
setlocal
set "_LOG_FILE=%~1"
set "_MAX_BYTES=%~2"
if exist "%_LOG_FILE%" (
    for %%I in ("%_LOG_FILE%") do (
        if %%~zI GEQ %_MAX_BYTES% (
            if exist "%_LOG_FILE%.1" del /f /q "%_LOG_FILE%.1" >nul 2>&1
            ren "%_LOG_FILE%" "%%~nxI.1"
        )
    )
)
endlocal
exit /b 0