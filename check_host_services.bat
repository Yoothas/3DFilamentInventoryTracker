@echo off
setlocal

cd /d "%~dp0"
set "PROJECT_DIR=%~dp0"
set "VENV_PY=%PROJECT_DIR%.venv\Scripts\python.exe"

if exist "%VENV_PY%" (
    "%VENV_PY%" "%PROJECT_DIR%host_status.py" %*
) else (
    where py >nul 2>nul
    if errorlevel 1 (
        python "%PROJECT_DIR%host_status.py" %*
    ) else (
        py "%PROJECT_DIR%host_status.py" %*
    )
)

set EXITCODE=%ERRORLEVEL%
endlocal & exit /b %EXITCODE%