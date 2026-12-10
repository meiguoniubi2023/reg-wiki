@echo off
chcp 65001 >nul
setlocal

:: Trigger zero-admin graceful restart of RegWiki background service via .run\restart.flag
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0restart_service.ps1"
echo.
pause
