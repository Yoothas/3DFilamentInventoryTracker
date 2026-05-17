@echo off
setlocal

cd /d "%~dp0"
set "PROJECT_DIR=%~dp0"
set "VENV_DIR=%PROJECT_DIR%.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "PY_FOR_VENV="
set "INSTALL_DEV=0"

if /I "%~1"=="--dev" set "INSTALL_DEV=1"

echo.
echo ==========================================
echo  3D Filament Inventory - Host Setup
echo ==========================================
echo.

call :SelectPythonForVenv
if not defined PY_FOR_VENV goto :MissingPython310

echo [Check] Python launcher selected: %PY_FOR_VENV%

if not exist "%PROJECT_DIR%data" mkdir "%PROJECT_DIR%data"
if not exist "%PROJECT_DIR%logs" mkdir "%PROJECT_DIR%logs"
if not exist "%PROJECT_DIR%backups" mkdir "%PROJECT_DIR%backups"
if "%INSTALL_DEV%"=="1" if not exist "%PROJECT_DIR%baseline_snapshots" mkdir "%PROJECT_DIR%baseline_snapshots"

if exist "%VENV_PY%" goto :ValidateVenv
goto :CreateVenv

:ValidateVenv
echo [Check] Verifying existing virtual environment Python version (>=3.10)...
"%VENV_PY%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if errorlevel 1 goto :RecreateVenv
goto :InstallRuntime

:RecreateVenv
echo [Warn] Existing .venv is missing or not usable on this machine. Recreating it...
rmdir /s /q ".venv" >nul 2>&1
if exist "%VENV_PY%" goto :RemoveVenvFail
goto :CreateVenv

:CreateVenv
echo [Setup] Creating .venv...
call %PY_FOR_VENV% -m venv ".venv"
if errorlevel 1 goto :CreateVenvFail

:InstallRuntime
echo [Setup] Upgrading pip...
"%VENV_PY%" -m pip install --upgrade pip
if errorlevel 1 goto :PipUpgradeFail

echo [Setup] Installing runtime requirements...
"%VENV_PY%" -m pip install -r requirements.txt
if errorlevel 1 goto :RuntimeInstallFail

if "%INSTALL_DEV%"=="1" goto :InstallDev
goto :VerifyRuntime

:InstallDev
echo [Setup] Installing dev requirements...
"%VENV_PY%" -m pip install -r requirements-dev.txt
if errorlevel 1 goto :DevInstallFail

:VerifyRuntime
echo [Check] Verifying core runtime imports...
"%VENV_PY%" -c "import flask, waitress, requests, streamlit, pandas, plotly" >nul 2>&1
if errorlevel 1 goto :VerifyRuntimeFail

echo.
echo [OK] Host setup completed.
echo [OK] Virtual environment: %VENV_DIR%
echo [OK] Runtime requirements installed.
if "%INSTALL_DEV%"=="1" echo [OK] Dev requirements installed.
echo.
echo Next steps:
echo   1. Run start_host_services.bat
echo   2. Run check_host_services.bat if you want to verify startup
echo.

endlocal
exit /b 0

:MissingPython310
echo [Error] Python 3.10 or newer is required.
echo Install Python 3.10+, then rerun setup_host_environment.bat.
endlocal
exit /b 1

:RemoveVenvFail
echo [Error] Failed to remove the existing .venv directory.
echo Close any shells using .venv and rerun setup_host_environment.bat.
endlocal
exit /b 1

:CreateVenvFail
echo [Error] Failed to create virtual environment.
endlocal
exit /b 1

:PipUpgradeFail
echo [Error] Failed to upgrade pip in .venv.
endlocal
exit /b 1

:RuntimeInstallFail
echo [Error] Failed to install runtime requirements.
endlocal
exit /b 1

:DevInstallFail
echo [Error] Failed to install dev requirements.
endlocal
exit /b 1

:VerifyRuntimeFail
echo [Error] Core runtime packages are still missing after setup.
endlocal
exit /b 1

:SelectPythonForVenv
set "PY_FOR_VENV="
where py >nul 2>nul
if not errorlevel 1 (
    for %%V in (3.13 3.12 3.11 3.10) do (
        py -%%V -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
        if not errorlevel 1 (
            set "PY_FOR_VENV=py -%%V"
            goto :eof
        )
    )
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 (
        set "PY_FOR_VENV=py -3"
        goto :eof
    )
)

python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    set "PY_FOR_VENV=python"
)
goto :eof