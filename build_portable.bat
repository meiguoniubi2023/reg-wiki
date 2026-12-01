@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_portable.ps1" %*
echo.
pause
