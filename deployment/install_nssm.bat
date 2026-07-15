@echo off
REM Install the trading bot as a Windows service via NSSM.
REM Requires nssm.exe on PATH (download from https://nssm.cc).
REM Run this script as Administrator.

SET "BOT_DIR=%~dp0.."
SET "SERVICE_NAME=TradingBotM5"
SET "VENV_PYTHON=%BOT_DIR%\.venv\Scripts\python.exe"
IF NOT EXIST "%VENV_PYTHON%" SET "VENV_PYTHON=python"

WHERE nssm >nul 2>&1
IF ERRORLEVEL 1 (
    echo ERROR: nssm.exe not found on PATH. Install NSSM first: https://nssm.cc
    exit /b 1
)

nssm install %SERVICE_NAME% "%VENV_PYTHON%" main.py
nssm set %SERVICE_NAME% AppDirectory "%BOT_DIR%"
nssm set %SERVICE_NAME% DisplayName "Trading Bot M5"
nssm set %SERVICE_NAME% Description "MetaTrader 5 trading bot (EMA+RSI)"
nssm set %SERVICE_NAME% AppStdout "%BOT_DIR%\logs\service.out.log"
nssm set %SERVICE_NAME% AppStderr "%BOT_DIR%\logs\service.err.log"
nssm set %SERVICE_NAME% AppRotateFiles 1
nssm set %SERVICE_NAME% AppRotateBytes 10485760
nssm set %SERVICE_NAME% AppExit Default Restart
nssm set %SERVICE_NAME% AppRestartDelay 5000

echo.
echo Service "%SERVICE_NAME%" installed. Starting...
nssm start %SERVICE_NAME%
echo Done. Use "nssm stop %SERVICE_NAME%" / "nssm remove %SERVICE_NAME%" to manage it.
