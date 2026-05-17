@echo off
setlocal

cd /d "%~dp0"
set "PROJECT_DIR=%~dp0"
set "CADDYFILE=%PROJECT_DIR%Caddyfile"
set "CADDY_ADMIN_ADDRESS=127.0.0.1:2019"
set "UPSTREAM_URL=http://127.0.0.1:54838"
set "LOCAL_PROXY_URL=http://127.0.0.1"
set "FRIENDLY_HOST=filamentdashboard"
set "FRIENDLY_URL=http://filamentdashboard"
set "CADDY_BIN="
set "CONFIG_STATUS=not_checked"
set "LOCAL_PROXY_OK=0"
set "UPSTREAM_OK=0"

echo.
echo ===========================================
echo  3D Filament Inventory - Check Caddy Proxy
echo ===========================================
echo.

call :ResolveCaddyBin
if errorlevel 1 (
    echo [Info] Caddy executable was not found in PATH or the local project folders.
) else (
    echo [Info] Caddy executable: %CADDY_BIN%
    if exist "%CADDYFILE%" (
        "%CADDY_BIN%" validate --config "%CADDYFILE%" --adapter caddyfile >nul 2>&1
        if errorlevel 1 (
            set "CONFIG_STATUS=invalid"
        ) else (
            set "CONFIG_STATUS=valid"
        )
    ) else (
        set "CONFIG_STATUS=missing"
    )
)

echo [Check] Port 80 listener...
call :DescribeListener 80

echo [Check] Caddy admin listener on %CADDY_ADMIN_ADDRESS% ...
call :DescribeListener 2019

echo [Check] Dashboard upstream at %UPSTREAM_URL% ...
call :CheckUrl "%UPSTREAM_URL%"
if not errorlevel 1 (
    set "UPSTREAM_OK=1"
    echo         OK
) else (
    echo         Not reachable
)

echo [Check] Local proxy at %LOCAL_PROXY_URL% ...
call :CheckUrl "%LOCAL_PROXY_URL%"
if not errorlevel 1 (
    set "LOCAL_PROXY_OK=1"
    echo         OK
) else (
    echo         Not reachable
)

echo [Check] Friendly name resolution for %FRIENDLY_HOST% ...
call :HostResolves "%FRIENDLY_HOST%"
if errorlevel 1 (
    echo         Not resolved on this PC yet.
) else (
    echo         Resolved. Checking %FRIENDLY_URL% ...
    call :CheckUrl "%FRIENDLY_URL%"
    if errorlevel 1 (
        echo         Resolved, but HTTP did not respond.
    ) else (
        echo         OK
    )
)

echo.
echo Config status: %CONFIG_STATUS%
echo Upstream URL: %UPSTREAM_URL%
echo Local proxy URL: %LOCAL_PROXY_URL%
echo Friendly LAN URL: %FRIENDLY_URL%
echo.
echo If %FRIENDLY_HOST% does not resolve, configure router local DNS or a hosts file entry.

if "%LOCAL_PROXY_OK%"=="1" if "%UPSTREAM_OK%"=="1" (
    endlocal
    exit /b 0
)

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

:HostResolves
setlocal
set "_HOST=%~1"
powershell -NoProfile -Command "try { [void][System.Net.Dns]::GetHostAddresses('%_HOST%'); exit 0 } catch { exit 1 }" >nul 2>&1
set "_EXIT=%ERRORLEVEL%"
endlocal & exit /b %_EXIT%

:DescribeListener
setlocal
set "_PORT=%~1"
powershell -NoProfile -Command "$listener = Get-NetTCPConnection -LocalPort %_PORT% -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; if ($listener) { Write-Host ('        Listening on port %_PORT% via PID ' + ($listener -join ', ')) } else { Write-Host '        No listener' }"
endlocal
exit /b 0