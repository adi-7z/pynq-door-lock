@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-door-lock.ps1"
if errorlevel 1 (
    pause
    exit /b 1
)
call "%~dp0Launch Door Lock.bat"
