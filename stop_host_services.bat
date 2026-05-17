@echo off
setlocal

cd /d "%~dp0"
set "PROJECT_DIR=%~dp0"
set "VENV_PY=%PROJECT_DIR%.venv\Scripts\python.exe"
set "API_PORT=54837"
set "DASHBOARD_PORT=54838"
set "LOG_DIR=%~dp0logs"
set "STOP_LOG=%LOG_DIR%\shutdown.log"
set "STOP_LOG_MAX_BYTES=524288"

if not exist "%LOG_DIR%" mkdir "%LOG_DIR%"
call :RotateLog "%STOP_LOG%" "%STOP_LOG_MAX_BYTES%"
>>"%STOP_LOG%" echo [%date% %time%] shutdown_begin
>>"%STOP_LOG%" echo [%date% %time%] shutdown_ports api=%API_PORT% dashboard=%DASHBOARD_PORT%

echo.
echo ===========================================
echo  3D Filament Inventory - Host Shutdown
echo ===========================================
echo.

echo [Stop] Stopping project-owned host processes on the standard ports...
if exist "%VENV_PY%" (
    "%VENV_PY%" "%PROJECT_DIR%host_status.py" --stop --api-port %API_PORT% --dashboard-port %DASHBOARD_PORT%
) else (
    where py >nul 2>nul
    if errorlevel 1 (
        python "%PROJECT_DIR%host_status.py" --stop --api-port %API_PORT% --dashboard-port %DASHBOARD_PORT%
    ) else (
        py "%PROJECT_DIR%host_status.py" --stop --api-port %API_PORT% --dashboard-port %DASHBOARD_PORT%
    )
)
set "STOP_EXIT=%ERRORLEVEL%"

if "%STOP_EXIT%"=="0" (
    echo [Done] Verified project-owned services are stopped.
    >>"%STOP_LOG%" echo [%date% %time%] shutdown_result success=true
) else (
    echo [Warn] One or more project-owned services may still be running.
    >>"%STOP_LOG%" echo [%date% %time%] shutdown_result success=false exit_code=%STOP_EXIT%
)
echo        This script only targets this project's standard host API/dashboard processes.
echo.
>>"%STOP_LOG%" echo [%date% %time%] shutdown_end

endlocal

exit /b %STOP_EXIT%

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
