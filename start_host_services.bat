@echo off
setlocal

cd /d "%~dp0"
set "PROJECT_DIR=%~dp0"
set "VENV_PY=%PROJECT_DIR%.venv\Scripts\python.exe"
set "API_PORT=54837"
set "DASHBOARD_PORT=54838"
set "API_WINDOW_TITLE=FILAMENT_HOST_API_54837"
set "DASH_WINDOW_TITLE=FILAMENT_HOST_DASH_54838"
set "LOG_DIR=%PROJECT_DIR%logs"
set "STARTUP_LOG=%LOG_DIR%\startup.log"
set "STARTUP_LOG_MAX_BYTES=1048576"
set "API_BIND_HOST=%FILAMENT_API_HOST%"
set "DASHBOARD_BIND_HOST=%FILAMENT_DASHBOARD_HOST%"

if not defined API_BIND_HOST set "API_BIND_HOST=127.0.0.1"
if not defined DASHBOARD_BIND_HOST set "DASHBOARD_BIND_HOST=0.0.0.0"

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"
call :RotateLog "%STARTUP_LOG%" "%STARTUP_LOG_MAX_BYTES%"
>>"%STARTUP_LOG%" echo [%date% %time%] startup_begin project_dir=%PROJECT_DIR%

echo.
echo ==========================================
echo  3D Filament Inventory - Host Startup
echo ==========================================
echo.

if not exist "%VENV_PY%" goto :MissingVenv

echo [Check] Verifying virtual environment Python version (>=3.10)...
>>"%STARTUP_LOG%" echo [%date% %time%] check_venv_python_version
"%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if errorlevel 1 goto :InvalidVenv

echo [Check] Verifying core dependencies...
>>"%STARTUP_LOG%" echo [%date% %time%] check_core_dependencies
"%VENV_PY%" -c "import flask, waitress, requests, streamlit, pandas, plotly" >nul 2>&1
if errorlevel 1 goto :MissingDeps

echo [Cleanup] Stopping previous project-owned host processes on target ports...
>>"%STARTUP_LOG%" echo [%date% %time%] cleanup_previous_processes
call :StopProjectHostProcesses >nul 2>&1

echo [Check] Ensuring target ports are free...
>>"%STARTUP_LOG%" echo [%date% %time%] check_target_ports
call :EnsurePortFree "%API_PORT%"
if errorlevel 1 goto :ApiPortBusy
call :EnsurePortFree "%DASHBOARD_PORT%"
if errorlevel 1 goto :DashboardPortBusy

echo [Start] Launching API and Dashboard...
>>"%STARTUP_LOG%" echo [%date% %time%] start_services api_port=%API_PORT% dashboard_port=%DASHBOARD_PORT%
if exist "%PROJECT_DIR%dashboard.py" goto :StartSplit
goto :StartConsolidated

:StartSplit
start "%API_WINDOW_TITLE%" /D "%PROJECT_DIR%" cmd /k ""%VENV_PY%" serve_api.py --host %API_BIND_HOST% --port %API_PORT% --app-env production --log-file api.log"
start "%DASH_WINDOW_TITLE%" /D "%PROJECT_DIR%" cmd /k ""%VENV_PY%" -m streamlit run dashboard.py --server.address %DASHBOARD_BIND_HOST% --server.port %DASHBOARD_PORT%"
goto :AfterStart

:StartConsolidated
start "%API_WINDOW_TITLE%" /D "%PROJECT_DIR%" cmd /k ""%VENV_PY%" serve_api.py --host %API_BIND_HOST% --port %API_PORT% --app-env production --log-file api.log"
start "%DASH_WINDOW_TITLE%" /D "%PROJECT_DIR%" cmd /k ""%VENV_PY%" -m streamlit run app.py --server.address %DASHBOARD_BIND_HOST% --server.port %DASHBOARD_PORT%"

:AfterStart

timeout /t 3 >nul
start "" "http://127.0.0.1:%DASHBOARD_PORT%"

echo.
echo Services launched in separate windows.
echo API window title: %API_WINDOW_TITLE%
echo Dashboard window title: %DASH_WINDOW_TITLE%
echo API bind host: %API_BIND_HOST%
echo Dashboard bind host: %DASHBOARD_BIND_HOST%
echo API health URL: http://127.0.0.1:%API_PORT%/
echo API expected at: http://127.0.0.1:%API_PORT%/api/filaments
echo Dashboard URL: http://127.0.0.1:%DASHBOARD_PORT%
echo Dashboard LAN access is enabled by default; API remains local-only unless FILAMENT_API_HOST is set explicitly.
echo To check window status and URL reachability, run check_host_services.bat
echo.
echo API logs: %LOG_DIR%\api.log
echo Admin audit logs: %LOG_DIR%\admin_audit.log
echo Startup logs: %STARTUP_LOG%
>>"%STARTUP_LOG%" echo [%date% %time%] services_urls api_health=http://127.0.0.1:%API_PORT%/ api_inventory=http://127.0.0.1:%API_PORT%/api/filaments dashboard=http://127.0.0.1:%DASHBOARD_PORT%
>>"%STARTUP_LOG%" echo [%date% %time%] services_started api_log=%LOG_DIR%\api.log

set "API_KEY_FILE=%PROJECT_DIR%data\api_key.txt"
set "ADMIN_API_KEY_FILE=%PROJECT_DIR%data\admin_api_key.txt"
if exist "%API_KEY_FILE%" (
    echo ==========================================
    echo  API key file: %API_KEY_FILE%
    echo  Full key hidden by default.
    if /I "%SHOW_API_KEY%"=="1" (
        set /p API_KEY=<"%API_KEY_FILE%"
        echo.
        echo  Full API key (SHOW_API_KEY=1^):
        call echo   %%API_KEY%%
        echo.
    ) else (
        echo  To print full key once, run from cmd:
        echo    set SHOW_API_KEY=1 ^&^& start_host_services.bat
    )
    echo  Stored in: %API_KEY_FILE%
    echo ==========================================
) else (
    echo [Info] API key will be generated on first request.
    echo       Check: %API_KEY_FILE%
)
>>"%STARTUP_LOG%" echo [%date% %time%] api_key_file=%API_KEY_FILE%

if exist "%ADMIN_API_KEY_FILE%" (
    echo ==========================================
    echo  Admin API key file: %ADMIN_API_KEY_FILE%
    echo  Full admin key hidden by default.
    if /I "%SHOW_ADMIN_API_KEY%"=="1" (
        set /p ADMIN_API_KEY=<"%ADMIN_API_KEY_FILE%"
        echo.
        echo  Full admin API key (SHOW_ADMIN_API_KEY=1^):
        call echo   %%ADMIN_API_KEY%%
        echo.
    ) else (
        echo  To print full admin key once, run from cmd:
        echo    set SHOW_ADMIN_API_KEY=1 ^&^& start_host_services.bat
    )
    echo  Stored in: %ADMIN_API_KEY_FILE%
    echo ==========================================
) else (
    echo [Info] Admin API key will be generated on first request.
    echo       Check: %ADMIN_API_KEY_FILE%
)
>>"%STARTUP_LOG%" echo [%date% %time%] admin_api_key_file=%ADMIN_API_KEY_FILE%
echo.
echo Use stop_host_services.bat to stop these windows.
echo.

echo If a service fails, check that window for the error.

timeout /t 5 >nul

>>"%STARTUP_LOG%" echo [%date% %time%] startup_end success=true

endlocal
exit /b 0

:MissingVenv
echo [Error] Virtual environment not found at: %VENV_PY%
>>"%STARTUP_LOG%" echo [%date% %time%] startup_end success=false reason=missing_venv
echo Run setup_host_environment.bat first, then rerun start_host_services.bat.
pause
endlocal
exit /b 1

:InvalidVenv
echo [Error] .venv is not usable on this machine or uses Python older than 3.10.
>>"%STARTUP_LOG%" echo [%date% %time%] startup_end success=false reason=invalid_venv
echo Run setup_host_environment.bat to recreate .venv, then rerun start_host_services.bat.
pause
endlocal
exit /b 1

:MissingDeps
echo [Error] Runtime dependencies are missing from .venv.
>>"%STARTUP_LOG%" echo [%date% %time%] startup_end success=false reason=missing_runtime_dependencies
echo Run setup_host_environment.bat to install requirements, then rerun start_host_services.bat.
pause
endlocal
exit /b 1

:ApiPortBusy
echo [Error] API port %API_PORT% is still in use after cleanup.
>>"%STARTUP_LOG%" echo [%date% %time%] startup_end success=false reason=api_port_busy port=%API_PORT%
echo Run stop_host_services.bat, then rerun start_host_services.bat.
pause
endlocal
exit /b 1

:DashboardPortBusy
echo [Error] Dashboard port %DASHBOARD_PORT% is still in use after cleanup.
>>"%STARTUP_LOG%" echo [%date% %time%] startup_end success=false reason=dashboard_port_busy port=%DASHBOARD_PORT%
echo Run stop_host_services.bat, then rerun start_host_services.bat.
pause
endlocal
exit /b 1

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

:EnsurePortFree
setlocal
set "_PORT=%~1"
powershell -NoProfile -Command "try { if (Get-NetTCPConnection -LocalPort %_PORT% -State Listen -ErrorAction SilentlyContinue) { exit 1 }; exit 0 } catch { exit 0 }" >nul 2>&1
set "_EXIT=%ERRORLEVEL%"
endlocal & exit /b %_EXIT%

:StopProjectHostProcesses
if exist "%VENV_PY%" (
    "%VENV_PY%" "%PROJECT_DIR%host_status.py" --stop --api-port %API_PORT% --dashboard-port %DASHBOARD_PORT%
    exit /b %ERRORLEVEL%
)

where py >nul 2>nul
if errorlevel 1 (
    python "%PROJECT_DIR%host_status.py" --stop --api-port %API_PORT% --dashboard-port %DASHBOARD_PORT%
    exit /b %ERRORLEVEL%
)

py "%PROJECT_DIR%host_status.py" --stop --api-port %API_PORT% --dashboard-port %DASHBOARD_PORT%
exit /b %ERRORLEVEL%
