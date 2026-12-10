@echo off
chcp 65001 >nul
setlocal

:: Check Administrator privileges; auto-prompt UAC elevation if needed
net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

:: Launch PowerShell interactive ops console with process-scoped Bypass (does not alter machine policy)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0manage.ps1"
if %errorlevel% neq 0 (
    echo.
    pause
)
