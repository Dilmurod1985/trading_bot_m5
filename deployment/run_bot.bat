@echo off
REM Run the trading bot with the virtual-environment Python.
REM Adjust the paths below to match your VPS layout.

SET "BOT_DIR=%~dp0.."
SET "VENV_PYTHON=%BOT_DIR%\.venv\Scripts\python.exe"
IF NOT EXIST "%VENV_PYTHON%" SET "VENV_PYTHON=python"

cd /d "%BOT_DIR%" || exit /b 1
"%VENV_PYTHON%" main.py
